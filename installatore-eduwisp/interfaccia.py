#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Installatore grafico di EduWISP Family: fa le domande e passa le risposte al motore."""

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

import risposte as controlli  # noqa: E402

QUI = os.path.dirname(os.path.abspath(__file__))
MOTORE = os.environ.get("EDUWISP_MOTORE", os.path.join(QUI, "motore.py"))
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
            and x["label"] != "EDUWISP_FAMILY" and not x["path"].startswith(("/dev/zram", "/dev/loop"))]


class Installatore(Gtk.Window):
    PASSI = ["Benvenuto", "Disco", "Rete", "Sito", "Accesso", "Amministratore", "Riepilogo", "Installazione", "Codice dei dati"]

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
        lato.pack_start(etichetta("Family · alpha"), False, False, 0)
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
        for i, crea in enumerate([self.benvenuto, self.disco, self.rete, self.sito, self.accesso,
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

    def benvenuto(self, b):
        b.add(etichetta("Questo programma installa il server del controllo familiare EduWISP."))
        b.add(etichetta("Ti servono: un indirizzo IP libero, un dominio e la connessione a Internet."))
        b.add(etichetta("Versione alpha: usa solo dati di esempio, mai dati veri di minori.", "avviso"))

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

    def sito(self, b):
        self.campo(b, "sito", "Dominio", aiuto="L'indirizzo da aprire nel browser e nelle app, per esempio family.example.org")
        b.add(etichetta("Come si raggiunge il server da Internet?"))
        self.esposizione = []
        g = None
        for chiave, t in (("interna", "Solo rete interna (prova)"), ("proxy", "Dietro un reverse proxy"), ("pubblico", "Ha un IP pubblico")):
            g = Gtk.RadioButton.new_with_label_from_widget(g, t)
            g.connect("toggled", lambda *_: self.campi["proxy"].set_sensitive(self.esposto() == "proxy"))
            self.esposizione.append((g, chiave))
            b.add(g)
        self.campo(b, "proxy", "Indirizzo IP del reverse proxy", aiuto="Inoltra TLS con il protocollo PROXY alla porta 8443").set_sensitive(False)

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
                        "eduwisp-dati, anche via SSH.", "spiega"))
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
        b.add(etichetta("Una copia è in /root/EDUWISP-CODICI.txt, dentro la parte cifrata.", "spiega"))
        self.pannello = etichetta("", "spiega")
        b.add(self.pannello)
        self.errore_sblocco = etichetta("", "errore")
        b.add(self.errore_sblocco)
        self.campo(b, "verifica", "Per controllo, scrivi gli ultimi 5 caratteri")

    # --- navigazione ----------------------------------------------------------------------
    def vai(self, passo):
        self.passo = passo
        for i, v in enumerate(self.voci):
            (v.get_style_context().add_class if i == passo else v.get_style_context().remove_class)("qui")
        self.errore.set_text("")
        self.indietro.set_visible(0 < passo < 7)
        self.avanti.set_visible(passo != 7)
        if passo != 7:
            self.set_default(self.avanti)  # nascosto al passo 7, perde il ruolo di predefinito
        self.avanti.set_sensitive(passo != 6)
        self.avanti.set_label({6: "Cancella il disco e installa", 8: "Riavvia"}.get(passo, "Avanti"))
        if passo == 4 and not self.campi["amministrazione"].get_text():
            self.campi["amministrazione"].set_text(controlli.rete_di(self.r["ip"]))
        if passo != 5:
            self.mostra_password.set_active(False)  # lasciando la pagina le password tornano nascoste
        if passo == 6:
            self.conferma.set_active(False)
            e = {"interna": "solo rete interna", "pubblico": "IP pubblico", "proxy": "reverse proxy " + self.r["proxy"]}[self.r["esposizione"]]
            self.testo_riepilogo.set_text(
                f"Disco da cancellare: {self.r['disco']}\n\nIndirizzo: {self.r['ip']}   Gateway: {self.r['gateway']}\nDNS: {self.r['dns']}\n\n"
                f"Sito: https://{self.r['sito']}   ({e})\n\nSSH: porta {self.r['porta']}, da {self.r['amministrazione']}\nApertura dei dati: {APERTURA[self.r['apertura']].format(**self.r)}\n\nAmministratore: {self.r['utente']} ({self.r['email']})\n")
        self.pagine.set_visible_child_name(str(passo))
        # Si può fare tutto da tastiera: il cursore parte dal primo campo della pagina.
        primo = {2: "ip", 3: "sito", 4: "amministrazione", 5: "email", 8: "verifica"}.get(passo)
        (self.campi[primo] if primo else self.conferma if passo == 6 else self.avanti).grab_focus()

    def leggi(self):
        self.r.update({k: (e.get_text() if k in ("password", "password2", "root", "root2") else e.get_text().strip())
                       for k, e in self.campi.items()})
        self.r["disco"] = next((p for g, p in self.scelte if g.get_active()), "")
        self.r["esposizione"] = self.esposto()
        self.r["apertura"] = self.aperto()

    def prosegui(self, _):
        self.leggi()
        controllo = {1: controlli.disco, 2: controlli.rete, 3: controlli.sito, 4: controlli.accesso, 5: controlli.amministratore}.get(self.passo)
        errore = controllo(self.r) if controllo else ""
        if self.passo == 4 and not errore:
            errore = controlli.tang(self.r)
        if self.passo == 8:
            if self.r["verifica"].lower() != self.codice[-5:]:
                errore = "Non corrisponde: ricontrolla il codice che hai scritto."
            else:
                subprocess.run([MOTORE, "riavvia"], check=False)
                return
        if errore:
            self.errore.set_text(errore)
            return
        self.vai(self.passo + 1)
        if self.passo == 7:
            threading.Thread(target=self.lavora, daemon=True).start()

    def lavora(self):
        """Le risposte passano al motore su stdin: mai sulla riga di comando."""
        p = subprocess.Popen([MOTORE, "installa"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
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
            self.errore.set_text("Installazione non riuscita: " + ultimo.get("testo", "errore sconosciuto") + "  Registro: /var/log/eduwisp-installatore.log")
            return
        self.codice = ultimo["codice"]
        self.etichetta_codice.set_text(self.codice)
        self.pannello.set_text(f"Pannello di gestione, dopo il primo avvio: https://{self.r['ip'].split('/')[0]}:9443 , utente admin "
                               "con la password di root scelta qui. Al primo accesso la cambi e colleghi l'app di autenticazione.")
        s = ultimo.get("sblocco", "")
        if s.startswith("non riuscito"):
            comando = "tpm" if self.r["apertura"] == "tpm" else self.r["tang"]
            self.errore_sblocco.set_text("Apertura automatica NON collegata (" + s[len("non riuscito: "):] + "). Dopo il primo accesso usa: eduwisp-dati collega " + comando)
        for k in ("password", "password2", "root", "root2"):
            self.campi[k].set_text("")
            self.r[k] = ""
        self.vai(8)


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
