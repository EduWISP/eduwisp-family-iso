#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Installatore grafico di EduWISP: fa le domande e passa le risposte al motore."""

import json
import os
import subprocess
import sys
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

import answers as checks  # noqa: E402

QUI = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.environ.get("EDUWISP_ENGINE", os.path.join(QUI, "engine.py"))
APERTURA = {"tpm": "TPM di questo server", "tang": "servizio Tang {tang}", "mano": "a mano, con il codice a ogni avvio"}


def tpm_presente():
    try:
        with open("/sys/class/tpm/tpm0/tpm_version_major") as f:
            return f.read().strip() == "2"
    except OSError:
        return False


CSS = b"""
window { background: #f8fafc; color: #0f172a; font-size: 12pt; }
.lato { background: #0f172a; padding: 28px 24px; }
.lato label { color: #94a3b8; padding: 7px 0; }
.lato .qui { color: #ffffff; font-weight: bold; }
.lato .marca { color: #ffffff; font-size: 20pt; font-weight: bold; }
.titolo { font-size: 20pt; font-weight: bold; }
.spiega { color: #475569; }
.errore { color: #b91c1c; font-weight: bold; }
.avviso { background: #fef3c7; color: #78350f; padding: 12px; border-radius: 8px; }
.codice { font-family: monospace; font-size: 24pt; font-weight: bold; padding: 18px; background: #ffffff; border-radius: 8px; }
entry { min-height: 36px; }
button { min-height: 38px; padding: 0 22px; }
button.avanti { background: #1d4ed8; color: #ffffff; border: none; text-shadow: none; }
button.avanti:disabled { background: #94a3b8; }
"""


def etichetta(testo, classe=None):
    e = Gtk.Label(label=testo, xalign=0, wrap=True, max_width_chars=68)
    if classe:
        e.get_style_context().add_class(classe)
    return e


def dischi():
    """Dischi interi scrivibili da almeno 20 GB, senza quello da cui si avvia l'installatore."""
    d = json.loads(subprocess.run(
        ["lsblk", "-bdJo", "PATH,SIZE,MODEL,TYPE,RO,FSTYPE,LABEL"], capture_output=True, text=True, check=True).stdout)
    return [x for x in d["blockdevices"] if x["type"] == "disk" and not x["ro"] and int(x["size"]) >= 20 * 10**9
            and x["label"] != "EDUWISP" and not x["path"].startswith(("/dev/zram", "/dev/loop"))]


def stabile(dev):
    """Percorso stabile del disco (by-id, poi by-path): il nome /dev/vdX può cambiare a ogni avvio.
    Serve al Backup, che deve ritrovare lo stesso disco (il ruolo rifiuta /dev/sdX)."""
    import glob
    for base in ("/dev/disk/by-id", "/dev/disk/by-path"):
        for link in sorted(glob.glob(base + "/*")):
            try:
                if os.path.realpath(link) == os.path.realpath(dev):
                    return link
            except OSError:
                pass
    return dev


class Installatore(Gtk.Window):
    PASSI = ["Benvenuto", "Componenti", "Disco", "Rete", "Server", "Accesso", "Amministratore", "Riepilogo", "Installazione", "Codice dei dati"]

    def p(self, nome):
        """Indice di un passo dal nome: niente numeri fissi, così aggiungere pagine non rompe nulla."""
        return self.PASSI.index(nome)

    def __init__(self):
        super().__init__(title="EduWISP")
        self.r = {}
        self.campi = {}
        self.passo = 0
        self.codice = ""
        tutto = Gtk.Box()
        lato = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        lato.get_style_context().add_class("lato")
        segno = GdkPixbuf.Pixbuf.new_from_file_at_scale(os.path.join(QUI, "eduwisp-mark.svg"), 84, 84, True)
        lato.pack_start(Gtk.Image(pixbuf=segno, halign=Gtk.Align.START), False, False, 0)
        lato.pack_start(etichetta("EduWISP", "marca"), False, False, 0)
        lato.pack_start(etichetta("beta"), False, False, 0)
        self.voci = [etichetta(p) for p in self.PASSI]
        for i, v in enumerate(self.voci):
            lato.pack_start(v, False, False, 10 if i == 0 else 0)
        tutto.pack_start(lato, False, False, 0)
        destra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=32)
        self.pagine = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        rotella = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        rotella.add(self.pagine)
        destra.pack_start(rotella, True, True, 0)
        self.errore = etichetta("", "errore")
        destra.pack_start(self.errore, False, False, 0)
        pulsanti = Gtk.Box(spacing=12, halign=Gtk.Align.END)
        self.indietro = Gtk.Button(label="Indietro")
        self.avanti = Gtk.Button(label="Avanti", can_default=True)
        self.avanti.get_style_context().add_class("avanti")
        self.indietro.connect("clicked", lambda _: self.vai(self.passo - 1))
        self.avanti.connect("clicked", self.prosegui)
        pulsanti.add(self.indietro)
        pulsanti.add(self.avanti)
        destra.pack_start(pulsanti, False, False, 0)
        tutto.pack_start(destra, True, True, 0)
        self.add(tutto)
        self.set_default(self.avanti)
        for i, crea in enumerate([self.benvenuto, self.componenti, self.disco, self.rete, self.sito, self.accesso,
                                  self.amministratore, self.riepilogo, self.installazione, self.mostra_codice]):
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            b.pack_start(etichetta(self.PASSI[i], "titolo"), False, False, 0)
            crea(b)
            self.pagine.add_named(b, str(i))
        self.connect("delete-event", lambda *_: True)

    # --- pagine ---------------------------------------------------------------------------
    def campo(self, b, nome, testo, valore="", aiuto="", segreto=False):
        b.pack_start(etichetta(testo), False, False, 0)
        e = Gtk.Entry(text=valore, visibility=not segreto, activates_default=True, hexpand=True)
        b.pack_start(e, False, False, 0)
        if aiuto:
            b.pack_start(etichetta(aiuto, "spiega"), False, False, 0)
        self.campi[nome] = e
        return e

    TASTIERE = [("it", "Italiana"), ("us", "Americana (US)"), ("gb", "Britannica (UK)"),
                ("de", "Tedesca"), ("fr", "Francese"), ("es", "Spagnola"), ("ch", "Svizzera")]

    def benvenuto(self, b):
        b.add(etichetta("Questo programma installa un server EduWISP."))
        b.add(etichetta("Ti servono: un indirizzo IP libero, un dominio e la connessione a Internet."))
        b.add(etichetta("Versione beta: usa solo dati di esempio, mai dati veri di minori.", "avviso"))
        b.add(etichetta("Tastiera (cambiala se i tasti non corrispondono):", "spiega"))
        self.tastiera = Gtk.ComboBoxText()
        for codice, nome in self.TASTIERE:
            self.tastiera.append(codice, nome)
        self.tastiera.connect("changed", self._cambia_tastiera)
        self.tastiera.set_active_id("it")  # default italiano; applica subito setxkbmap
        b.add(self.tastiera)

    def _cambia_tastiera(self, combo):
        layout = combo.get_active_id() or "it"
        subprocess.run(["setxkbmap", layout], check=False)

    COMPONENTI = [
        ("school", "Scuola", "Il server della scuola: registro, dispositivi, app Studente."),
        ("family", "Famiglia", "Il controllo familiare: posizione e uso dei telefoni dei figli."),
        ("proxy", "Proxy (bordo)", "Il reverse proxy che pubblica gli altri server su Internet. Da solo, su una macchina dedicata."),
        ("backup", "Backup", "L'archivio cifrato dei backup. Da solo, su una macchina dedicata."),
    ]

    def componenti(self, b):
        b.add(etichetta("Cosa installa questa macchina?"))
        b.add(etichetta("Scuola e Famiglia possono stare insieme sulla stessa macchina. Proxy e Backup "
                        "vanno ognuno su una macchina dedicata.", "spiega"))
        self.componenti_scelte = {}
        for chiave, nome, aiuto in self.COMPONENTI:
            c = Gtk.CheckButton(label=nome)
            c.connect("toggled", lambda *_: self.aggiorna_componenti())
            b.add(c)
            b.add(etichetta(aiuto, "spiega"))
            self.componenti_scelte[chiave] = c
        self.componenti_scelte["school"].set_active(True)
        self.componenti_scelte["family"].set_active(True)

    def componenti_attivi(self):
        return [k for k, c in self.componenti_scelte.items() if c.get_active()]

    def aggiorna_componenti(self):
        """Proxy e Backup escludono tutto il resto: scegliendo uno dei due, gli altri si
        deselezionano (non solo si disabilitano) così la scelta resta sempre valida."""
        if getattr(self, "_agg_comp", False):
            return
        self._agg_comp = True
        attivi = self.componenti_attivi()
        solo = next((k for k in ("backup", "proxy") if k in attivi), None)
        for k, c in self.componenti_scelte.items():
            if solo is not None and k != solo:
                c.set_active(False)
            c.set_sensitive(solo is None or k == solo)
        self._agg_comp = False

    def disco(self, b):
        b.add(etichetta("Il disco scelto verrà cancellato. Il sistema resta in chiaro e si avvia da solo; i dati delle famiglie vanno in una parte cifrata. Prima c'è un'ultima conferma.", "avviso"))
        b.add(etichetta("Si usa un solo disco. In una VM fai i backup, per esempio con Proxmox Backup Server; su un computer usa almeno un RAID 1.", "spiega"))
        self.scelte = []
        gruppo = None
        for d in dischi():
            t = f"{d['path']}   {int(d['size']) / 10**9:.0f} GB   {(d['model'] or '').strip()}"
            gruppo = Gtk.RadioButton.new_with_label_from_widget(gruppo, t)
            self.scelte.append((gruppo, d["path"]))
            b.add(gruppo)
        if not self.scelte:
            b.add(etichetta("Nessun disco adatto: servono almeno 20 GB.", "errore"))

    def rete(self, b):
        b.add(etichetta("La rete si imposta a mano: un server deve avere sempre lo stesso indirizzo.", "spiega"))
        self.campo(b, "ip", "Indirizzo IP con la maschera", aiuto="Per esempio 192.168.1.29/24")
        self.campo(b, "gateway", "Gateway", aiuto="Per esempio 192.168.1.1")
        self.campo(b, "dns", "Server DNS", "9.9.9.9 1.1.1.1")
        self.box_rete_wan = self._box(b)
        self.box_rete_wan.add(etichetta("Solo proxy: qui sopra l'indirizzo della rete locale (LAN) e il Gateway "
                                        "di default (di solito il router o l'host della LAN). Qui sotto l'indirizzo "
                                        "pubblico (WAN).", "spiega"))
        self.campo(self.box_rete_wan, "ip_wan", "Indirizzo IP pubblico (WAN) con la maschera",
                   aiuto="Per esempio 203.0.113.10/29")

    def _box(self, parent):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        parent.add(box)
        return box

    def _area(self):
        """TextView incorniciato per testi lunghi (certificati, credenziali). Restituisce (vista, cornice)."""
        vista = Gtk.TextView(monospace=True, wrap_mode=Gtk.WrapMode.CHAR)
        rotella = Gtk.ScrolledWindow(min_content_height=90, hexpand=True)
        rotella.add(vista)
        cornice = Gtk.Frame()
        cornice.add(rotella)
        return (vista, cornice)

    def _testo(self, area):
        buf = area[0].get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

    def tls_metodo(self):
        return next(k for g, k in self.tls if g.get_active())

    def dns_provider_scelto(self):
        return next(k for g, k in self.dns_prov if g.get_active())

    def aggiorna_tls(self):
        m = self.tls_metodo()
        self.box_carica.set_visible(m == "carica")
        self.box_acme.set_visible(m in ("http01", "dns01"))
        self.box_dns.set_visible(m == "dns01")

    def sito(self, b):
        self.campo(b, "sito", "Nome del server (FQDN)", aiuto="Nome di questa macchina, per esempio eduwisp.example.org")
        # Gruppi mostrati/nascosti in vai() secondo i componenti scelti.
        self.box_scuola = self._box(b)
        self.campo(self.box_scuola, "sito_scuola", "Dominio della Scuola", aiuto="Da aprire nel browser e nelle app, per esempio scuola.example.org")
        self.demo = Gtk.CheckButton(label="Importa i dati di esempio (istituto dimostrativo)")
        self.box_scuola.add(self.demo)
        self.box_famiglia = self._box(b)
        self.campo(self.box_famiglia, "sito_famiglia", "Dominio della Famiglia", aiuto="Per esempio famiglia.example.org")
        # Proxy: siti pubblicati, uno per riga: nome indirizzo porta domini (separati da spazio o virgola)
        self.box_proxy = self._box(b)
        self.box_proxy.add(etichetta("Siti pubblicati dal proxy, uno per riga:  nome  indirizzo  porta  domini"))
        self.proxy_siti = Gtk.TextView(monospace=True)
        self.proxy_siti.get_buffer().set_text("scuola 10.0.0.19 8443 scuola.example.org\nfamiglia 10.0.0.21 8443 famiglia.example.org")
        cornice = Gtk.Frame()
        cornice.add(self.proxy_siti)
        self.box_proxy.add(cornice)
        # Backup: gli archivi stanno sul disco principale (cifrato); nessun disco dedicato.
        self.box_backup = self._box(b)
        self.box_backup.add(etichetta("Gli archivi dei backup stanno sul disco principale, cifrati. La ridondanza è esterna: RAID del sistema oppure backup della VM (per esempio Proxmox Backup Server).", "spiega"))
        # Esposizione (solo per i server applicativi).
        self.box_esposizione = self._box(b)
        self.box_esposizione.add(etichetta("Come si raggiunge il server da Internet?"))
        self.esposizione = []
        g = None
        for chiave, t in (("interna", "Solo rete interna (prova)"), ("proxy", "Dietro un reverse proxy"), ("pubblico", "Ha un IP pubblico")):
            g = Gtk.RadioButton.new_with_label_from_widget(g, t)
            g.connect("toggled", lambda *_: self.campi["proxy"].set_sensitive(self.esposto() == "proxy"))
            self.esposizione.append((g, chiave))
            self.box_esposizione.add(g)
        self.campo(self.box_esposizione, "proxy", "Indirizzo IP del reverse proxy", aiuto="Inoltra TLS con il protocollo PROXY alla porta 8443").set_sensitive(False)

        # Certificato HTTPS dei server applicativi (Scuola/Famiglia).
        self.box_cert = self._box(b)
        self.box_cert.add(etichetta("Certificato HTTPS (Scuola/Famiglia)"))
        self.tls = []
        g = None
        for chiave, t in (("autofirmato", "Autofirmato (solo per prove: il browser avvisa, le app non si collegano)"),
                          ("carica", "Carica un certificato che ho gia"),
                          ("http01", "Let's Encrypt - verifica HTTP (server raggiungibile da Internet sulla porta 80)"),
                          ("dns01", "Let's Encrypt - verifica DNS (anche dietro proxy/NAT, o certificato wildcard)")):
            g = Gtk.RadioButton.new_with_label_from_widget(g, t)
            g.connect("toggled", lambda *_: self.aggiorna_tls())
            self.tls.append((g, chiave))
            self.box_cert.add(g)
        self.tls[0][0].set_active(True)
        self.box_carica = self._box(self.box_cert)
        self.box_carica.add(etichetta("Certificato completo (catena, formato PEM):"))
        self.tls_cert = self._area()
        self.box_carica.add(self.tls_cert[1])
        self.box_carica.add(etichetta("Chiave privata (formato PEM):"))
        self.tls_key = self._area()
        self.box_carica.add(self.tls_key[1])
        self.box_acme = self._box(self.box_cert)
        self.campo(self.box_acme, "acme_email", "Email per Let's Encrypt (avvisi di scadenza)")
        self.box_dns = self._box(self.box_cert)
        self.box_dns.add(etichetta("Provider DNS:"))
        self.dns_prov = []
        g = None
        for chiave in checks.PROVIDER_DNS:
            g = Gtk.RadioButton.new_with_label_from_widget(g, chiave)
            self.dns_prov.append((g, chiave))
            self.box_dns.add(g)
        self.dns_prov[0][0].set_active(True)
        self.box_dns.add(etichetta("Credenziali del provider, come le vuole certbot (una per riga). Esempi - "
                                   "rfc2136: dns_rfc2136_server, dns_rfc2136_port, dns_rfc2136_name, dns_rfc2136_secret, dns_rfc2136_algorithm; "
                                   "cloudflare: dns_cloudflare_api_token; route53: le variabili AWS; desec/infomaniak/google: il relativo token o file.", "spiega"))
        self.dns_cred = self._area()
        self.box_dns.add(self.dns_cred[1])

    def mostra_campi_server(self):
        """Mostra solo i campi che servono ai componenti scelti."""
        comp = self.componenti_attivi()
        app = "school" in comp or "family" in comp
        self.box_scuola.set_visible("school" in comp)
        self.box_famiglia.set_visible("family" in comp)
        self.box_proxy.set_visible("proxy" in comp)
        self.box_backup.set_visible("backup" in comp)
        self.box_esposizione.set_visible(app)
        self.box_cert.set_visible(app)
        if app:
            self.aggiorna_tls()

    def proxy_siti_lista(self):
        buf = self.proxy_siti.get_buffer()
        testo = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        return checks.parse_siti(testo)

    def esposto(self):
        return next(k for g, k in self.esposizione if g.get_active())

    def accesso(self, b):
        self.campo(b, "amministrazione", "Rete di amministrazione", aiuto="Solo da qui si entra in SSH come root")
        self.campo(b, "porta", "Porta SSH", "22")
        b.add(etichetta("Apertura dei dati cifrati all'avvio (il sistema si avvia comunque da solo):"))
        tpm = tpm_presente()
        self.apertura = []
        g = None
        for chiave, t in (("tpm", "Con il TPM di questo server" + ("" if tpm else " (non trovato)")),
                          ("tang", "Con un servizio Tang nella rete interna"),
                          ("mano", "A mano, con il codice dei dati a ogni avvio")):
            g = Gtk.RadioButton.new_with_label_from_widget(g, t)
            g.connect("toggled", lambda *_: self.campi["tang"].set_sensitive(self.aperto() == "tang"))
            self.apertura.append((g, chiave))
            b.add(g)
        self.apertura[0][0].set_sensitive(tpm)
        self.apertura[0 if tpm else 2][0].set_active(True)
        self.campo(b, "tang", "Indirizzo del servizio Tang", aiuto="Per esempio http://192.168.1.28:7500, su una macchina della rete interna "
                   "che non sia esposta a Internet").set_sensitive(False)
        b.add(etichetta("TPM: i dati si aprono da soli solo su questo server; protegge il disco portato via da solo, non il server intero. "
                        "Su Proxmox serve «TPM State» v2.0 nella VM. Se l'apertura automatica non riesce, si usa il codice: "
                        "eduwisp-data, anche via SSH.", "spiega"))
        b.add(etichetta("Dopo l'installazione entra dal tuo PC con ssh root@IP e la password di root che scegli nella prossima pagina. "
                        "Uno script ti farà cambiare la password e mettere la tua chiave SSH, poi spegnerà l'accesso con password. "
                        "Hai 24 ore; dopo si riapre solo dalla console.", "avviso"))

    def aperto(self):
        return next(k for g, k in self.apertura if g.get_active())

    def amministratore(self, b):
        self.campo(b, "email", "Email")
        self.campo(b, "utente", "Nome utente EduWISP", "admin")
        self.campo(b, "password", "Password EduWISP (almeno 12 caratteri)", segreto=True)
        self.campo(b, "password2", "Ripeti la password EduWISP", segreto=True)
        self.campo(b, "root", "Password di root, per il primo accesso (diversa dall'altra)", segreto=True)
        self.campo(b, "root2", "Ripeti la password di root", segreto=True)
        mostra = Gtk.CheckButton(label="Mostra le password")
        mostra.connect("toggled", lambda c: [self.campi[k].set_visibility(c.get_active()) for k in ("password", "password2", "root", "root2")])
        b.add(mostra)
        self.mostra_password = mostra

    def riepilogo(self, b):
        self.testo_riepilogo = etichetta("")
        b.add(self.testo_riepilogo)
        self.conferma = Gtk.CheckButton(label="Ho capito: il contenuto di questo disco verrà cancellato per sempre")
        self.conferma.connect("toggled", lambda c: self.avanti.set_sensitive(c.get_active()))
        b.add(self.conferma)

    def installazione(self, b):
        self.barra = Gtk.ProgressBar(show_text=True, margin_top=20)
        b.add(self.barra)
        self.stato = etichetta("Preparazione…", "spiega")
        b.add(self.stato)

    def mostra_codice(self, b):
        b.add(etichetta("Scrivi questo codice e conservalo FUORI dal server. Apre i dati quando l'apertura automatica non funziona: se lo perdi, perdi i dati.", "avviso"))
        self.etichetta_codice = Gtk.Label(selectable=False)
        self.etichetta_codice.get_style_context().add_class("codice")
        b.add(self.etichetta_codice)
        b.add(etichetta("Una copia è in /root/EDUWISP-CREDENZIALI.txt (chiave e credenziali), dentro la parte cifrata.", "spiega"))
        self.pannello = etichetta("", "spiega")
        b.add(self.pannello)
        self.errore_sblocco = etichetta("", "errore")
        b.add(self.errore_sblocco)
        self.campo(b, "verifica", "Per controllo, scrivi gli ultimi 5 caratteri")

    # --- navigazione ----------------------------------------------------------------------
    def vai(self, passo):
        self.passo = passo
        install, riep, codice = self.p("Installazione"), self.p("Riepilogo"), self.p("Codice dei dati")
        for i, v in enumerate(self.voci):
            (v.get_style_context().add_class if i == passo else v.get_style_context().remove_class)("qui")
        self.errore.set_text("")
        self.indietro.set_visible(0 < passo < install)
        self.avanti.set_visible(passo != install)
        if passo != install:
            self.set_default(self.avanti)  # nascosto in Installazione, perde il ruolo di predefinito
        self.avanti.set_sensitive(passo != riep)
        self.avanti.set_label({riep: "Cancella il disco e installa", codice: "Riavvia"}.get(passo, "Avanti"))
        if passo == self.p("Rete"):
            self.box_rete_wan.set_visible("proxy" in self.componenti_attivi())
        if passo == self.p("Server"):
            self.mostra_campi_server()
        if passo == self.p("Accesso") and not self.campi["amministrazione"].get_text():
            self.campi["amministrazione"].set_text(checks.rete_di(self.r["ip"]))
        if passo != self.p("Amministratore"):
            self.mostra_password.set_active(False)  # lasciando la pagina le password tornano nascoste
        if passo == riep:
            self.conferma.set_active(False)
            self.testo_riepilogo.set_text(self.riassunto())
        self.pagine.set_visible_child_name(str(passo))
        # Si può fare tutto da tastiera: il cursore parte dal primo campo della pagina.
        primo = {self.p("Rete"): "ip", self.p("Server"): "sito", self.p("Accesso"): "amministrazione",
                 self.p("Amministratore"): "email", codice: "verifica"}.get(passo)
        (self.campi[primo] if primo else self.conferma if passo == riep else self.avanti).grab_focus()

    def riassunto(self):
        comp = self.componenti_attivi()
        nomi = ", ".join(n for k, n, _ in self.COMPONENTI if k in comp)
        if "proxy" in comp and self.r.get("ip_wan"):
            rete = [f"Indirizzo locale (LAN): {self.r['ip']}",
                    f"Indirizzo pubblico (WAN): {self.r['ip_wan']}   Gateway: {self.r['gateway']}"]
        else:
            rete = [f"Indirizzo: {self.r['ip']}   Gateway: {self.r['gateway']}"]
        righe = [f"Componenti: {nomi}", "", f"Disco da cancellare: {self.r['disco']}", "",
                 *rete, f"DNS: {self.r['dns']}", ""]
        if "school" in comp:
            righe.append(f"Scuola: https://{self.r['sito_scuola']}" + ("   (con dati di esempio)" if self.r.get("demo") else ""))
        if "family" in comp:
            righe.append(f"Famiglia: https://{self.r['sito_famiglia']}")
        if "proxy" in comp:
            righe.append(f"Proxy: {len(self.proxy_siti_lista())} siti pubblicati")
        if "backup" in comp:
            righe.append("Backup: archivi sul disco principale (cifrati)")
        if "school" in comp or "family" in comp:
            e = {"interna": "solo rete interna", "pubblico": "IP pubblico", "proxy": "reverse proxy " + self.r["proxy"]}[self.r["esposizione"]]
            righe.append(f"Esposizione: {e}")
        if "school" in comp or "family" in comp:
            tlsnomi = {"autofirmato": "autofirmato (prove)", "carica": "caricato",
                       "http01": "Let's Encrypt (HTTP-01)", "dns01": "Let's Encrypt (DNS-01)"}
            righe.append(f"Certificato: {tlsnomi.get(self.r.get('tls_metodo', 'autofirmato'))}")
        righe += ["", f"Server: {self.r['sito']}", f"SSH: porta {self.r['porta']}, da {self.r['amministrazione']}",
                  f"Apertura dei dati: {APERTURA[self.r['apertura']].format(**self.r)}", "",
                  f"Amministratore: {self.r['utente']} ({self.r['email']})"]
        return "\n".join(righe)

    def leggi(self):
        self.r.update({k: (e.get_text() if k in ("password", "password2", "root", "root2") else e.get_text().strip())
                       for k, e in self.campi.items()})
        self.r["disco"] = next((p for g, p in self.scelte if g.get_active()), "")
        self.r["esposizione"] = self.esposto()
        self.r["apertura"] = self.aperto()
        self.r["componenti"] = " ".join(self.componenti_attivi())
        self.r["tastiera"] = self.tastiera.get_active_id() or "it"
        self.r["demo"] = "sì" if self.demo.get_active() else ""
        self.r["rp_sites"] = json.dumps(self.proxy_siti_lista())
        self.r["tls_metodo"] = self.tls_metodo()
        self.r["tls_cert"] = self._testo(self.tls_cert)
        self.r["tls_key"] = self._testo(self.tls_key)
        self.r["dns_provider"] = self.dns_provider_scelto()
        self.r["dns_credenziali"] = self._testo(self.dns_cred)

    def prosegui(self, _):
        self.leggi()
        controllo = {self.p("Componenti"): checks.componenti, self.p("Disco"): checks.disco,
                     self.p("Rete"): checks.rete, self.p("Server"): checks.sito,
                     self.p("Accesso"): checks.accesso, self.p("Amministratore"): checks.amministratore}.get(self.passo)
        errore = controllo(self.r) if controllo else ""
        if self.passo == self.p("Server") and not errore:
            errore = checks.proxy_siti(self.r)
        if self.passo == self.p("Server") and not errore:
            errore = checks.certificato(self.r)
        if self.passo == self.p("Accesso") and not errore:
            errore = checks.tang(self.r)
        if self.passo == self.p("Codice dei dati"):
            if self.r["verifica"].lower() != self.codice[-5:]:
                errore = "Non corrisponde: ricontrolla il codice che hai scritto."
            else:
                subprocess.run([ENGINE, "riavvia"], check=False)
                return
        if errore:
            self.errore.set_text(errore)
            return
        self.vai(self.passo + 1)
        if self.passo == self.p("Installazione"):
            threading.Thread(target=self.lavora, daemon=True).start()

    def lavora(self):
        """Le risposte passano al motore su stdin: mai sulla riga di comando."""
        p = subprocess.Popen([ENGINE, "installa"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        p.stdin.write(json.dumps(self.r))
        p.stdin.close()
        ultimo = {}
        for riga in p.stdout:
            try:
                ultimo = json.loads(riga)
            except ValueError:
                continue
            GLib.idle_add(self.progresso, ultimo)
        GLib.idle_add(self.finito, p.wait(), ultimo)

    def progresso(self, m):
        self.barra.set_fraction(m.get("percento", 0) / 100)
        self.barra.set_text(f"{m.get('percento', 0)}%")
        self.stato.set_text(m.get("testo", ""))

    def finito(self, esito, ultimo):
        if esito or not ultimo.get("codice"):
            self.errore.set_text("Installazione non riuscita: " + ultimo.get("testo", "errore sconosciuto") + "  Registro: /var/log/eduwisp-installer.log")
            return
        self.codice = ultimo["codice"]
        self.etichetta_codice.set_text(self.codice)
        # Dove accedere e con quali credenziali: prima che le password vengano cancellate (sotto).
        self.pannello.set_text("Dove accedere, dopo il primo avvio:\n" + "\n".join(checks.accessi(self.r))
                               + "\nUna copia è in /root/EDUWISP-CREDENZIALI.txt. Al primo accesso al pannello "
                               "colleghi l'app di autenticazione.")
        s = ultimo.get("sblocco", "")
        if s.startswith("non riuscito"):
            comando = "tpm" if self.r["apertura"] == "tpm" else self.r["tang"]
            self.errore_sblocco.set_text("Apertura automatica NON collegata (" + s[len("non riuscito: "):] + "). Dopo il primo accesso usa: eduwisp-data collega " + comando)
        for k in ("password", "password2", "root", "root2"):
            self.campi[k].set_text("")
            self.r[k] = ""
        self.vai(self.p("Codice dei dati"))


def main():
    stile = Gtk.CssProvider()
    stile.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), stile, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    f = Installatore()
    s = Gdk.Screen.get_default()
    f.set_default_size(s.get_width(), s.get_height())
    f.set_decorated(False)
    f.show_all()
    if "--foto" not in sys.argv:
        f.fullscreen()
    f.vai(0)
    if len(sys.argv) > 1 and sys.argv[1] == "--foto":
        foto(f, sys.argv[2])
    Gtk.main()


def foto(f, cartella):
    """Solo per le prove: valori di esempio e un'immagine per pagina."""
    esempio = dict(ip="192.168.1.29/24", gateway="192.168.1.1", sito="family.example.org", proxy="192.168.1.28", email="admin@example.org")
    for k, v in esempio.items():
        f.campi[k].set_text(v)
    f.esposizione[1][0].set_active(True)
    f.codice = "abcde-fghjk-mnpqr-stuvw-xyz23"
    f.etichetta_codice.set_text(f.codice)
    f.barra.set_fraction(0.4)
    f.barra.set_text("40%")

    def passo(i):
        if i >= len(f.PASSI):
            Gtk.main_quit()
            return False
        f.leggi()
        f.vai(i)
        GLib.timeout_add(500, scatta, i)
        return False

    def scatta(i):
        w = f.get_window()
        Gdk.pixbuf_get_from_window(w, 0, 0, w.get_width(), w.get_height()).savev(f"{cartella}/{i}.png", "png", [], [])
        passo(i + 1)
        return False

    GLib.timeout_add(500, passo, 0)


if __name__ == "__main__":
    main()
