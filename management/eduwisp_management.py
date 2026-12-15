#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Pannello web di gestione del server EduWISP (ADR-0033), per ora in sola lettura.

Solo dalla rete di gestione, password più codice TOTP, nessun terminale, nessun dato di minori.
  eduwisp-management serve                       avvia il pannello (dal servizio systemd)
  eduwisp-management certificato                 crea il certificato del pannello se manca e ne stampa l'impronta
  eduwisp-management utente aggiungi NOME        crea un utente (password e app di autenticazione)
  eduwisp-management utente iniziale NOME        utente da completare al primo accesso (password da stdin)
  eduwisp-management utente elimina NOME
  eduwisp-management utente elenco
Usa solo la libreria standard di Python: meno codice di terzi da verificare.
"""

import base64
import getpass
import hashlib
import hmac
import html
import http.server
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse

CARTELLA = os.environ.get("EDUWISP_GESTIONE_CONF", "/etc/eduwisp-management")
CONF = CARTELLA + "/conf.json"
UTENTI = CARTELLA + "/utenti.json"
TLS_CERT = CARTELLA + "/tls.pem"
TLS_CHIAVE = CARTELLA + "/tls.key"
QUI = os.path.dirname(os.path.abspath(__file__))
UTENTE_SERVIZIO = "eduwisp-management"

SESSIONE_INATTIVA = 15 * 60
SESSIONE_MASSIMA = 8 * 3600
TENTATIVI = 5
FINESTRA_TENTATIVI = 10 * 60
CORPO_MASSIMO = 4096
# I servizi che non esistono su questo server (family o backup) non compaiono.
SERVIZI = ["eduwisp-data", "eduwisp", "eduwisp-worker", "eduwisp-beat", "nginx", "postgresql", "valkey-server",
           "suricata", "fail2ban", "nftables", "monit", "auditd", "ssh", "eduwisp-management"]
ARCHIVI = "/srv/borg"
SERVER_AUTORIZZATI = "/etc/eduwisp-backup/server.json"
RICHIESTA_CERT = CARTELLA + "/cert-request.json"
RISULTATO_CERT = CARTELLA + "/cert-result.json"
DNS_INI = "/etc/letsencrypt/eduwisp-dns.ini"
PROVIDER_DNS = ("rfc2136", "cloudflare", "route53", "google", "desec", "infomaniak")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ATTESA_CERT = 180
SITI_PROXY = "/etc/eduwisp-proxy/sites.json"
RICHIESTA_PROXY = CARTELLA + "/proxy-request.json"
RISULTATO_PROXY = CARTELLA + "/proxy-result.json"
ATTESA_PROXY = 60
NOME_SITO = re.compile(r"\A[a-z0-9][a-z0-9_]{0,62}\Z")
DOMINIO_SITO = re.compile(r"\A[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+\Z")
INDIRIZZO_SITO = re.compile(r"\A[A-Za-z0-9.:_-]{1,253}\Z")
INTESTAZIONI = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000",
}


# --- password e TOTP (RFC 6238), provati nei test --------------------------------------------
def impronta_password(password, sale=None, n=2 ** 15, r=8, p=1):
    sale = sale or secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=sale, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(sale).decode()}${base64.b64encode(h).decode()}"


def password_giusta(password, impronta):
    try:
        _, n, r, p, sale, h = impronta.split("$")
        prova = impronta_password(password, base64.b64decode(sale), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(prova.split("$")[-1], h)


IMPRONTA_FINTA = impronta_password(secrets.token_urlsafe(16))


def password_debole(password, ripetuta):
    if password != ripetuta:
        return "Le due password non sono uguali."
    if len(password) < 12:
        return "Almeno 12 caratteri."
    if len(set(password)) < 6:
        return "Troppi caratteri ripetuti."
    return ""


def segreto_totp():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def codice_totp(segreto, passo):
    chiave = base64.b32decode(segreto + "=" * (-len(segreto) % 8))
    h = hmac.new(chiave, struct.pack(">Q", passo), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1000000:06d}"


def passo_totp_valido(segreto, codice, adesso=None, ultimo=-1):
    """Restituisce il passo usato (per non accettarlo due volte) oppure None."""
    if not re.fullmatch(r"\d{6}", codice or ""):
        return None
    attuale = int((adesso if adesso is not None else time.time()) // 30)
    for passo in (attuale - 1, attuale, attuale + 1):
        if passo > ultimo and hmac.compare_digest(codice_totp(segreto, passo), codice):
            return passo
    return None


def uri_totp(nome, segreto, server):
    etichetta = urllib.parse.quote(f"EduWISP gestione:{nome}@{server}")
    return f"otpauth://totp/{etichetta}?secret={segreto}&issuer=EduWISP%20gestione&digits=6&period=30"


def nome_valido(nome):
    return bool(re.fullmatch(r"[a-z][a-z0-9._-]{1,31}", nome or ""))


# --- rete di gestione --------------------------------------------------------------------------
def reti(conf):
    return [ipaddress.ip_network(r, strict=False) for r in conf.get("reti", []) if r.strip()]


def ammesso(indirizzo, elenco):
    try:
        ip = ipaddress.ip_address(indirizzo.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip.version == r.version and ip in r for r in elenco)


# --- stato del server, solo lettura --------------------------------------------------------------
def leggi(percorso, predefinito=""):
    try:
        with open(percorso) as f:
            return f.read()
    except OSError:
        return predefinito


def comando(*args, tempo=15):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=tempo, check=False)
        return r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def dimensione(n):
    for unita in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unita == "TB":
            return f"{n:.1f} {unita}" if unita != "B" else f"{n} B"
        n /= 1024
    return ""


def durata(secondi):
    g, resto = divmod(int(secondi), 86400)
    o, resto = divmod(resto, 3600)
    m = resto // 60
    return (f"{g} g " if g else "") + (f"{o} h " if o or g else "") + f"{m} min"


def montato(punto):
    return any(r.split()[1] == punto for r in leggi("/proc/mounts").splitlines() if len(r.split()) > 1)


def disco(punto):
    try:
        s = os.statvfs(punto)
    except OSError:
        return None
    totale = s.f_blocks * s.f_frsize
    libero = s.f_bavail * s.f_frsize
    return {"punto": punto, "totale": totale, "usato": totale - s.f_bfree * s.f_frsize, "libero": libero}


def memoria():
    valori = {}
    for riga in leggi("/proc/meminfo").splitlines():
        k, _, v = riga.partition(":")
        if v.strip().endswith("kB"):
            valori[k] = int(v.split()[0]) * 1024
    return valori.get("MemTotal", 0), valori.get("MemAvailable", 0)


def secure_boot():
    for nome in os.listdir("/sys/firmware/efi/efivars") if os.path.isdir("/sys/firmware/efi/efivars") else []:
        if nome.startswith("SecureBoot-"):
            try:
                with open("/sys/firmware/efi/efivars/" + nome, "rb") as f:
                    return "attivo" if f.read()[-1:] == b"\x01" else "spento"
            except OSError:
                return "sconosciuto"
    return "avvio BIOS" if not os.path.isdir("/sys/firmware/efi") else "spento"


def proprieta(*unita, campi):
    """Legge proprietà di più unità systemd con un solo comando."""
    testo = comando("systemctl", "show", "--property=" + ",".join(["Id"] + campi), "--", *unita)
    risultato, attuale = {}, {}
    for riga in testo.splitlines() + [""]:
        if not riga:
            if attuale.get("Id"):
                risultato[attuale["Id"]] = attuale
            attuale = {}
            continue
        k, _, v = riga.partition("=")
        attuale[k] = v
    return risultato


def servizi():
    p = proprieta(*[s + ".service" for s in SERVIZI], campi=["LoadState", "ActiveState", "SubState", "UnitFileState"])
    elenco = []
    for s in SERVIZI:
        d = p.get(s + ".service", {})
        if d.get("LoadState") == "not-found":
            continue
        elenco.append({"nome": s, "attivo": d.get("ActiveState", "?"), "dettaglio": d.get("SubState", ""),
                       "abilitato": d.get("UnitFileState", "")})
    return elenco


def falliti():
    return [r.split()[0] for r in comando("systemctl", "list-units", "--failed", "--plain", "--no-legend").splitlines() if r.split()]


def backup():
    p = proprieta("eduwisp-backup.service", "eduwisp-backup.timer",
                  campi=["Result", "ExecMainExitTimestamp", "ExecMainStatus", "ActiveState", "NextElapseUSecRealtime",
                         "LastTriggerUSec", "LoadState"])
    s, t = p.get("eduwisp-backup.service", {}), p.get("eduwisp-backup.timer", {})
    if s.get("LoadState") in (None, "not-found"):
        return None
    return {"esito": s.get("Result", ""), "codice": s.get("ExecMainStatus", ""), "fine": s.get("ExecMainExitTimestamp", ""),
            "in_corso": s.get("ActiveState") == "activating", "prossimo": t.get("NextElapseUSecRealtime", ""),
            "ultimo_avvio": t.get("LastTriggerUSec", "")}


def certificato(nome):
    """Il certificato che vede chi apre il sito: lo si chiede a nginx, come un browser."""
    if not nome:
        return None
    try:
        contesto = ssl.create_default_context()
        contesto.check_hostname = False
        contesto.verify_mode = ssl.CERT_NONE
        with socket.create_connection(("127.0.0.1", 443), timeout=5) as s:
            with contesto.wrap_socket(s, server_hostname=nome) as t:
                der = t.getpeercert(binary_form=True)
    except OSError:
        return None
    try:
        r = subprocess.run(["openssl", "x509", "-inform", "DER", "-noout", "-enddate", "-issuer", "-subject"],
                           input=der, capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    valori = dict(r.partition("=")[::2] for r in r.stdout.decode().splitlines())
    scadenza = valori.get("notAfter", "")
    try:
        giorni = int((ssl.cert_time_to_seconds(scadenza) - time.time()) // 86400)
    except ValueError:
        giorni = None
    emittente = valori.get("issuer", "")
    return {"scadenza": scadenza, "giorni": giorni, "emittente": emittente,
            "autofirmato": emittente.strip() == valori.get("subject", "").strip()}


class Aggiornamenti:
    """«apt-get -s» è lento: il risultato vale 10 minuti."""
    def __init__(self):
        self.blocco = threading.Lock()
        self.quando = 0
        self.valore = None

    def __call__(self):
        with self.blocco:
            if self.valore is None or time.time() - self.quando > 600:
                righe = [r for r in comando("apt-get", "-s", "-o", "Debug::NoLocking=1", "dist-upgrade", tempo=60).splitlines()
                         if r.startswith("Inst ")]
                self.valore = {"totale": len(righe), "sicurezza": sum("-security" in r for r in righe),
                               "riavvio": os.path.exists("/run/reboot-required")}
                self.quando = time.time()
            return self.valore


aggiornamenti = Aggiornamenti()


def archivi():
    """Server di backup: quali server EduWISP possono scrivere qui (elenco pubblico, senza segreti)."""
    if not os.path.exists(SERVER_AUTORIZZATI) and not os.path.isdir(ARCHIVI):
        return None
    try:
        elenco = json.loads(leggi(SERVER_AUTORIZZATI, "[]") or "[]")
    except ValueError:
        elenco = []
    return {"montato": montato(ARCHIVI), "server": [{"nome": str(x.get("name", "")), "indirizzo": str(x.get("address", "")),
                                                     "quota": str(x.get("quota", ""))} for x in elenco if isinstance(x, dict)]}


def stato(conf):
    totale, disponibile = memoria()
    uptime = float((leggi("/proc/uptime", "0").split() or ["0"])[0])
    cifrati = os.path.exists("/etc/eduwisp-data.conf")
    dati_aperti = montato("/srv/dati")
    nota_dati = " ".join(r.strip() for r in leggi("/etc/issue.d/eduwisp-data.issue").splitlines() if r.strip())
    return {
        "nome": socket.getfqdn(),
        "indirizzi": comando("hostname", "-I").split(),
        "sistema": next((r.split("=", 1)[1].strip('"') for r in leggi("/etc/os-release").splitlines()
                         if r.startswith("PRETTY_NAME=")), ""),
        "kernel": os.uname().release,
        "acceso_da": durata(uptime),
        "carico": " ".join(leggi("/proc/loadavg").split()[:3]),
        "memoria": (totale - disponibile, totale),
        "secure_boot": secure_boot(),
        "tpm": "presente" if leggi("/sys/class/tpm/tpm0/tpm_version_major").strip() == "2" else "assente",
        "cifrati": cifrati,
        "dati_aperti": dati_aperti,
        "nota_dati": nota_dati,
        "dischi": [d for d in (disco("/"), disco("/srv/dati") if dati_aperti else None,
                               disco(ARCHIVI) if montato(ARCHIVI) else None) if d],
        "archivi": archivi(),
        "servizi": servizi(),
        "falliti": falliti(),
        "backup": backup(),
        "con_sito": bool(conf.get("sito")),
        "certificato": certificato(conf.get("sito", "")),
        "aggiornamenti": aggiornamenti(),
    }


# --- pagine ------------------------------------------------------------------------------------
def e(testo):
    return html.escape(str(testo), quote=True)


def siti_proxy():
    """Legge la fonte unica dei siti del proxy. Ritorna (is_proxy, elenco)."""
    if not os.path.exists(SITI_PROXY):
        return False, []
    try:
        with open(SITI_PROXY) as f:
            siti = json.load(f)
        return True, siti if isinstance(siti, list) else []
    except (OSError, ValueError):
        return True, []


def pagina(titolo, corpo, utente="", attivo=""):
    testa = (f'<form method="post" action="/esci" class="esci"><input type="hidden" name="csrf" value="{{csrf}}">'
             f'<span>{e(utente)}</span><button>Esci</button></form>') if utente else ""
    schede = ""
    if utente:
        voci = [("/", "Stato", "stato")]
        if os.path.exists(SITI_PROXY):
            voci.append(("/proxy", "Proxy", "proxy"))
        voci.append(("/certificato", "Certificato", "certificato"))
        voci.append(("/sicurezza", "Sicurezza", "sicurezza"))
        schede = '<nav class="schede">' + "".join(
            f'<a href="{h}"{" class=\"qui\"" if k == attivo else ""}>{e(t)}</a>' for h, t, k in voci) + "</nav>"
    return f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(titolo)} · EduWISP gestione</title><link rel="stylesheet" href="/style.css"></head>
<body><header><img src="/logo.svg" alt="" width="32" height="32"><strong>EduWISP</strong><span class="sotto">gestione</span>{testa}</header>
{schede}
<main>{corpo}</main><footer>Pannello raggiungibile solo dalla rete di gestione. Ogni accesso è registrato.</footer></body></html>"""


def pagina_accesso(errore="", messaggio=""):
    avviso = (f'<p class="errore" role="alert">{e(errore)}</p>' if errore else "") + \
        (f'<p class="fatto" role="status">{e(messaggio)}</p>' if messaggio else "")
    return pagina("Accesso", f"""<section class="accesso"><h1>Accesso</h1>{avviso}
<form method="post" action="/accesso" autocomplete="off">
<input type="hidden" name="csrf" value="{{csrf}}">
<label>Utente<input name="utente" required autocomplete="username" autocapitalize="none" spellcheck="false" autofocus></label>
<label>Password<input name="password" type="password" required autocomplete="current-password"></label>
<label>Codice OTP (app Authenticator)<input name="codice" inputmode="numeric" pattern="[0-9]{{6}}" maxlength="6" autocomplete="one-time-code"></label>
<p class="nota">Utente <code>admin</code> e la password di root scelta nell'installatore. Il codice serve solo se hai attivato l'app di autenticazione; altrimenti lascialo vuoto.</p>
<button>Entra</button></form></section>""")


def pagina_sicurezza(attivo, segreto, utente, messaggio="", errore=""):
    avviso = (f'<p class="errore" role="alert">{e(errore)}</p>' if errore else "") + \
        (f'<p class="fatto" role="status">{e(messaggio)}</p>' if messaggio else "")
    if attivo:
        corpo = """<p>La verifica in due passaggi (app di autenticazione) è <strong>attiva</strong>: ad ogni accesso chiede anche il codice dell'app.</p>
<form method="post" action="/sicurezza" onsubmit="return confirm('Disattivare la verifica in due passaggi?')">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="azione" value="disattiva">
<button class="pericolo">Disattiva la verifica in due passaggi</button></form>"""
    elif segreto:
        corpo = f"""<p>Inquadra il QR con l'app (Aegis, FreeOTP, Google Authenticator…):</p>
<img src="/qr.svg" alt="QR per l'app di autenticazione" class="qr" width="220" height="220">
<p class="nota">Oppure inserisci a mano la chiave: <code>{e(segreto)}</code></p>
<form method="post" action="/sicurezza" autocomplete="off">
<input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="azione" value="conferma">
<label>Codice OTP (le 6 cifre dell'app)<input name="codice" inputmode="numeric" pattern="[0-9]{{6}}" maxlength="6" required autocomplete="one-time-code"></label>
<button>Attiva la verifica in due passaggi</button></form>"""
    else:
        corpo = """<p>La verifica in due passaggi è <strong>facoltativa</strong> e ora <strong>non è attiva</strong>: entri con utente e password.</p>
<p>Attivala per chiedere anche un codice dell'app di autenticazione ad ogni accesso: consigliato, perché il pannello ha accesso completo al server.</p>
<form method="post" action="/sicurezza">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="azione" value="avvia">
<button>Attiva la verifica in due passaggi</button></form>"""
    return pagina("Sicurezza", f'<section class="accesso larga"><h1>Sicurezza</h1>{avviso}{corpo}</section>', utente, "sicurezza")


def qr_svg(testo):
    try:
        return subprocess.run(["qrencode", "-t", "SVG", "-m", "2", "-o", "-", testo], capture_output=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


AVVIO = {"enabled": "parte all'avvio", "disabled": "manuale", "static": "su richiesta", "masked": "bloccato",
         "enabled-runtime": "parte all'avvio", "indirect": "su richiesta", "generated": "automatico", "alias": "alias"}


NOMI_DISCHI = {"/": "Sistema", "/srv/dati": "Dati cifrati", ARCHIVI: "Archivi"}


def badge(buono, testo, avviso=False):
    classe = "ok" if buono else ("attenzione" if avviso else "male")
    return f'<span class="badge {classe}">{e(testo)}</span>'


def pagina_stato(s, utente):
    usata, totale = s["memoria"]
    righe_servizi = "".join(
        f"<tr><td>{e(v['nome'])}</td><td>{badge(v['attivo'] == 'active', 'attivo' if v['attivo'] == 'active' else v['attivo'], v['attivo'] in ('activating', 'inactive') and v['nome'] == 'eduwisp-data')}</td>"
        f"<td>{e(AVVIO.get(v['abilitato'], v['abilitato']))}</td></tr>" for v in s["servizi"])
    dischi = "".join(
        f"<tr><td>{e(NOMI_DISCHI.get(d['punto'], d['punto']))} <code>{e(d['punto'])}</code></td>"
        f"<td>{dimensione(d['usato'])} di {dimensione(d['totale'])}</td>"
        f"<td>{badge(d['libero'] > d['totale'] * 0.15, dimensione(d['libero']) + ' liberi', d['libero'] > d['totale'] * 0.05)}</td></tr>"
        for d in s["dischi"])
    b = s["backup"]
    if b is None:
        testo_backup = "<p>Backup non configurato.</p>"
    else:
        if b["in_corso"]:
            ultimo = badge(True, "in corso")
        elif not b["fine"]:
            ultimo = badge(False, "nessuno dall'accensione del server", True)
        elif b["esito"] == "success" and b["codice"] in ("0", ""):
            ultimo = f"{badge(True, 'riuscito')} {e(b['fine'])}"
        else:
            ultimo = f"{badge(False, 'NON riuscito')} {e(b['fine'])} ({e(b['esito'])})"
        testo_backup = (f"<p>Ultimo: {ultimo}</p><p>Ultimo avvio programmato: {e(b['ultimo_avvio'] or '—')}</p>"
                        f"<p>Prossimo: {e(b['prossimo'] or '—')}</p>")
    c = s["certificato"]
    if c is None:
        testo_cert = f"<p>{badge(False, 'non leggibile')} nginx non risponde sulla porta 443.</p>"
    else:
        buono = not c["autofirmato"] and (c["giorni"] or 0) > 14
        etichetta = "autofirmato" if c["autofirmato"] else f"scade tra {c['giorni']} giorni"
        testo_cert = (f"<p>{badge(buono, etichetta, (c['giorni'] or 0) > 0)}</p>"
                      f"<p>Emesso da: {e(c['emittente'])}<br>Scadenza: {e(c['scadenza'])}</p>")
    a = s["aggiornamenti"]
    testo_agg = (f"<p>{badge(a['totale'] == 0, str(a['totale']) + ' in attesa', a['sicurezza'] == 0)}"
                 f" di cui di sicurezza: {a['sicurezza']}</p>"
                 + (f"<p>{badge(False, 'serve un riavvio', True)}</p>" if a["riavvio"] else ""))
    falliti = ("<p>" + badge(True, "nessuno") + "</p>") if not s["falliti"] else \
        "<ul>" + "".join(f"<li>{badge(False, f)}</li>" for f in s["falliti"]) + "</ul>"
    sezione_dati = ""
    if s.get("cifrati", True):
        sezione_dati = (f"<section><h2>Dati cifrati</h2><p>{badge(s['dati_aperti'], 'aperti' if s['dati_aperti'] else 'CHIUSI')}</p>"
                        f"<p>{e(s['nota_dati'])}</p>"
                        + ("" if s["dati_aperti"] else "<p>Per aprirli: <code>eduwisp-data</code> via SSH, con il codice dei dati.</p>")
                        + "</section>")
    sezione_archivi = ""
    a_ = s.get("archivi")
    if a_ is not None:
        righe = "".join(f"<tr><td>{e(x['nome'])}</td><td><code>{e(x['indirizzo'])}</code></td><td>{e(x['quota'])}</td></tr>"
                        for x in a_["server"]) or "<tr><td>Nessun server autorizzato: <code>eduwisp-backup-server aggiungi</code></td></tr>"
        sezione_archivi = (f"<section><h2>Archivi</h2><p>{badge(a_['montato'], 'disco degli archivi montato' if a_['montato'] else 'disco degli archivi NON montato')}</p>"
                           f"<table>{righe}</table><p class=\"nota\">Gli archivi sono cifrati dai server: qui non si possono leggere.</p></section>")
    corpo = f"""<h1>{e(s['nome'])}</h1>
<p class="sotto">{e(' · '.join(s['indirizzi']) or 'indirizzi non leggibili')} · <a href="/">Aggiorna</a></p>
<div class="griglia">
{sezione_dati}
<section><h2>Sistema</h2><table>
<tr><td>Sistema</td><td>{e(s['sistema'])}</td></tr><tr><td>Kernel</td><td>{e(s['kernel'])}</td></tr>
<tr><td>Acceso da</td><td>{e(s['acceso_da'])}</td></tr><tr><td>Carico</td><td>{e(s['carico'])}</td></tr>
<tr><td>Memoria</td><td>{dimensione(usata)} di {dimensione(totale)}</td></tr>
<tr><td>Secure Boot</td><td>{badge(s['secure_boot'] == 'attivo', s['secure_boot'], True)}</td></tr>
<tr><td>TPM 2.0</td><td>{e(s['tpm'])}</td></tr></table></section>
<section><h2>Dischi</h2><table>{dischi}</table></section>
{sezione_archivi}{'' if b is None else f'<section><h2>Backup</h2>{testo_backup}</section>'}
{'' if not s.get('con_sito', True) else f'<section><h2>Certificato del sito</h2>{testo_cert}</section>'}
<section><h2>Aggiornamenti</h2>{testo_agg}</section>
<section><h2>Servizi</h2><table>{righe_servizi}</table></section>
<section><h2>Unità con errori</h2>{falliti}</section>
</div>"""
    return pagina("Stato", corpo, utente, attivo="stato")


def pagina_certificato(info, con_sito, utente, messaggio="", errore=""):
    avviso = (f'<p class="errore" role="alert">{e(errore)}</p>' if errore else "") + \
        (f'<p class="fatto" role="status">{e(messaggio)}</p>' if messaggio else "")
    if not con_sito:
        corpo = f'<h1>Certificato</h1>{avviso}<section><p>Questo server non pubblica un sito, quindi non ha un certificato HTTPS.</p></section>'
        return pagina("Certificato", corpo, utente, attivo="certificato")
    if info is None:
        stato_cert = '<p>Impossibile leggere il certificato attuale (nginx non risponde sulla 443).</p>'
    else:
        buono = not info["autofirmato"] and (info["giorni"] or 0) > 14
        et = "autofirmato" if info["autofirmato"] else f"scade tra {info['giorni']} giorni"
        stato_cert = (f'<p>{badge(buono, et, (info["giorni"] or 0) > 0)}</p>'
                      f'<table><tr><td>Emesso da</td><td>{e(info["emittente"])}</td></tr>'
                      f'<tr><td>Scadenza</td><td>{e(info["scadenza"])}</td></tr></table>')
    creds = "impostate" if os.path.exists(DNS_INI) else "non impostate"
    opzioni = "".join(f'<option value="{e(x)}">{e(x)}</option>' for x in PROVIDER_DNS)
    corpo = f"""<h1>Certificato del sito</h1>{avviso}
<section><h2>Attuale</h2>{stato_cert}</section>
<section><h2>Carica un certificato</h2>
<form method="post" action="/certificato" autocomplete="off">
<input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="metodo" value="carica">
<label>Certificato completo (catena, PEM)<textarea name="cert" rows="6" spellcheck="false"></textarea></label>
<label>Chiave privata (PEM)<textarea name="key" rows="6" spellcheck="false"></textarea></label>
<button>Carica e attiva</button></form></section>
<section><h2>Let's Encrypt</h2>
<form method="post" action="/certificato" autocomplete="off">
<input type="hidden" name="csrf" value="{{csrf}}">
<label>Email per gli avvisi di scadenza<input name="email" type="email" required></label>
<fieldset><legend>Verifica</legend>
<label><input type="radio" name="metodo" value="http01" checked> HTTP (porta 80, server raggiungibile da Internet)</label>
<label><input type="radio" name="metodo" value="dns01"> DNS (anche dietro proxy/NAT, o wildcard)</label></fieldset>
<label>Provider DNS<select name="provider">{opzioni}</select></label>
<label>Credenziali del provider, come le vuole certbot (una per riga)<textarea name="credenziali" rows="5" spellcheck="false"></textarea></label>
<p class="nota">Credenziali DNS attuali: <strong>{creds}</strong>. Lasciale vuote per tenere quelle gia salvate. Valgono solo per la verifica DNS.</p>
<button>Ordina / Rinnova ora</button></form></section>
<section><h2>Rinnovo</h2>
<form method="post" action="/certificato">
<input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="metodo" value="rinnova">
<button>Rinnova ora il certificato Let's Encrypt</button></form></section>"""
    return pagina("Certificato", corpo, utente, attivo="certificato")


def nuovo_elenco(dati, siti):
    """Valida l'azione e costruisce il nuovo elenco di siti. Ritorna (errore, nuovi)."""
    azione = dati.get("azione", "")
    if azione not in ("aggiungi", "rimuovi"):
        return "Azione non valida.", siti
    if azione == "rimuovi":
        name = dati.get("name", "")
        nuovi = [x for x in siti if x.get("name") != name]
        if len(nuovi) == len(siti):
            return "Sito inesistente.", siti
        return "", nuovi
    name = dati.get("name", "").strip()
    address = dati.get("address", "").strip()
    domini = [d.strip().lower().rstrip(".") for d in re.split(r"[\s,]+", dati.get("domains", "")) if d.strip()]
    try:
        port = int(dati.get("port", "8443"))
    except ValueError:
        return "Porta non valida.", siti
    if not NOME_SITO.match(name):
        return "Nome del sito non valido (minuscole, cifre, _).", siti
    if any(x.get("name") == name for x in siti):
        return "Esiste già un sito con questo nome.", siti
    if not INDIRIZZO_SITO.match(address):
        return "Indirizzo del server di destinazione non valido.", siti
    if not 1 <= port <= 65535:
        return "Porta fuori intervallo.", siti
    if not domini:
        return "Indica almeno un dominio.", siti
    gia = {d for x in siti for d in x.get("domains", [])}
    for d in domini:
        if not DOMINIO_SITO.match(d):
            return f"Dominio non valido: {d}", siti
        if d in gia:
            return f"Il dominio {d} è già pubblicato da un altro sito.", siti
    return "", siti + [{"name": name, "domains": domini, "address": address, "port": port}]


def pagina_proxy(siti, utente, messaggio="", errore=""):
    avviso = (f'<p class="errore" role="alert">{e(errore)}</p>' if errore else "") + \
        (f'<p class="fatto" role="status">{e(messaggio)}</p>' if messaggio else "")
    if siti:
        righe = "".join(
            f'<tr><td><code>{e(x.get("name",""))}</code></td>'
            f'<td>{e(", ".join(x.get("domains", [])))}</td>'
            f'<td><code>{e(x.get("address",""))}:{e(x.get("port",8443))}</code></td>'
            f'<td><form method="post" action="/proxy" onsubmit="return confirm(\'Rimuovere il sito?\')">'
            f'<input type="hidden" name="csrf" value="{{csrf}}">'
            f'<input type="hidden" name="azione" value="rimuovi">'
            f'<input type="hidden" name="name" value="{e(x.get("name",""))}">'
            f'<button class="pericolo">Rimuovi</button></form></td></tr>'
            for x in siti)
        tabella = (f'<table><tr><th>Sito</th><th>Domini</th><th>Destinazione</th><th></th></tr>{righe}</table>')
    else:
        tabella = "<p>Nessun sito pubblicato. Aggiungine uno qui sotto.</p>"
    corpo = f"""<h1>Proxy (siti pubblicati)</h1>{avviso}
<p class="nota">Il proxy legge solo il nome del sito (SNI) e inoltra la connessione cifrata al server di destinazione: non decifra nulla e non tiene registri. Il certificato HTTPS sta sul server di destinazione.</p>
<section><h2>Siti</h2>{tabella}</section>
<section><h2>Aggiungi un sito</h2>
<form method="post" action="/proxy" autocomplete="off">
<input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="azione" value="aggiungi">
<label>Nome breve (minuscole, cifre, _)<input name="name" required pattern="[a-z0-9][a-z0-9_]*" maxlength="63"></label>
<label>Domini (uno o più, separati da spazio o virgola)<input name="domains" required placeholder="scuola.esempio.it demo.esempio.it"></label>
<label>Indirizzo del server di destinazione<input name="address" required placeholder="10.0.0.20"></label>
<label>Porta (di solito 8443)<input name="port" type="number" min="1" max="65535" value="8443"></label>
<button>Aggiungi e pubblica</button></form></section>"""
    return pagina("Proxy", corpo, utente, attivo="proxy")


# --- server ------------------------------------------------------------------------------------
def registra(messaggio):
    print(messaggio, flush=True)


class Pannello:
    def __init__(self, conf, utenti):
        self.conf = conf
        self.reti = reti(conf)
        self.utenti = utenti
        self.sessioni = {}
        self.errori = {}
        self.ultimo_passo = {}
        self.blocco = threading.Lock()

    def troppi(self, chiave):
        adesso = time.time()
        with self.blocco:
            recenti = [t for t in self.errori.get(chiave, []) if adesso - t < FINESTRA_TENTATIVI]
            self.errori[chiave] = recenti
            return len(recenti) >= TENTATIVI

    def sbagliato(self, *chiavi):
        with self.blocco:
            for k in chiavi:
                self.errori.setdefault(k, []).append(time.time())

    def accedi(self, nome, password, codice, ip):
        """Restituisce (token, errore). Stessa risposta per utente, password o codice sbagliati.
        Un utente creato dall'installatore entra solo con la password e può solo completare il primo accesso."""
        if self.troppi("ip:" + ip) or self.troppi("utente:" + nome):
            return None, "Troppi tentativi: riprova tra qualche minuto."
        dati = self.utenti.get(nome) if nome_valido(nome) else None
        buona = password_giusta(password, dati["password"] if dati else IMPRONTA_FINTA) and dati is not None
        passo = None
        if buona and dati.get("totp"):
            with self.blocco:
                passo = passo_totp_valido(dati["totp"], codice, ultimo=self.ultimo_passo.get(nome, -1))
                if passo is not None:
                    self.ultimo_passo[nome] = passo
        elif buona:
            passo = 0  # 2FA facoltativo non attivo: si entra con la sola password (ADR-0033)
        if not buona or passo is None:
            self.sbagliato("ip:" + ip, "utente:" + nome)
            registra(f"accesso RIFIUTATO utente={nome!r} da {ip}")
            return None, "Utente, password o codice non validi."
        token = secrets.token_urlsafe(32)
        with self.blocco:
            self.sessioni[token] = {"utente": nome, "inizio": time.time(), "ultima": time.time(),
                                    "csrf": secrets.token_urlsafe(24), "segreto_2fa": ""}
        registra(f"accesso riuscito utente={nome!r} da {ip}")
        return token, ""

    def avvia_2fa(self, token):
        """Attivazione facoltativa del 2FA: genera un segreto e lo tiene in sessione fino alla conferma."""
        s = self.sessione(token)
        if not s:
            return None
        if not s.get("segreto_2fa"):
            s["segreto_2fa"] = segreto_totp()
        return s["segreto_2fa"]

    def attiva_2fa(self, token, codice, ip):
        """Conferma il 2FA con un codice dell'app. Restituisce un errore o ""."""
        s = self.sessione(token)
        if not s or not s.get("segreto_2fa"):
            return "Sessione scaduta: riprova."
        if passo_totp_valido(s["segreto_2fa"], codice) is None:
            return "Codice non valido: controlla che l'ora del telefono sia giusta e riprova."
        dati = self.utenti.get(s["utente"], {})
        with self.blocco:
            nuovi = dict(self.utenti)
            nuovi[s["utente"]] = {**dati, "totp": s["segreto_2fa"]}
            nuovi[s["utente"]].pop("da_completare", None)
            salva_utenti(nuovi)
            self.utenti = nuovi
        s["segreto_2fa"] = ""
        registra(f"2FA attivato utente={s['utente']!r} da {ip}")
        return ""

    def disattiva_2fa(self, token, ip):
        """Disattiva il 2FA: si torna all'accesso con la sola password."""
        s = self.sessione(token)
        if not s:
            return
        dati = self.utenti.get(s["utente"], {})
        with self.blocco:
            nuovi = dict(self.utenti)
            nuovi[s["utente"]] = {**dati, "totp": ""}
            salva_utenti(nuovi)
            self.utenti = nuovi
        s["segreto_2fa"] = ""
        registra(f"2FA disattivato utente={s['utente']!r} da {ip}")

    def sessione(self, token):
        if not token:
            return None
        adesso = time.time()
        with self.blocco:
            s = self.sessioni.get(token)
            if s and (adesso - s["ultima"] > SESSIONE_INATTIVA or adesso - s["inizio"] > SESSIONE_MASSIMA):
                del self.sessioni[token]
                s = None
            if s:
                s["ultima"] = adesso
            return s

    def esci(self, token):
        with self.blocco:
            return self.sessioni.pop(token, None)


def cookie(intestazione, nome):
    for parte in (intestazione or "").split(";"):
        k, _, v = parte.strip().partition("=")
        if k == nome:
            return v
    return ""


class Richiesta(http.server.BaseHTTPRequestHandler):
    server_version = "EduWISP"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    pannello = None

    def log_message(self, formato, *args):
        pass  # gli accessi contano: li registra Pannello, senza parametri né cookie

    def ip(self):
        indirizzo = self.client_address[0]
        return indirizzo[7:] if indirizzo.startswith("::ffff:") and "." in indirizzo else indirizzo

    def rispondi(self, codice, corpo=b"", tipo="text/html; charset=utf-8", extra=None):
        if isinstance(corpo, str):
            corpo = corpo.encode()
        self.send_response(codice)
        for k, v in INTESTAZIONI.items():
            self.send_header(k, v)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def vai(self, dove, extra=None):
        self.rispondi(303, b"", extra=[("Location", dove)] + (extra or []))

    def con_csrf(self, testo, token):
        return testo.replace("{csrf}", token)

    def controlla_rete(self):
        if ammesso(self.ip(), self.pannello.reti):
            return True
        registra(f"richiesta rifiutata da {self.ip()}: fuori dalla rete di gestione")
        self.close_connection = True
        self.rispondi(403, "Solo dalla rete di gestione.", "text/plain; charset=utf-8")
        return False

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.controlla_rete():
            return
        percorso = urllib.parse.urlsplit(self.path).path
        if percorso == "/style.css":
            return self.rispondi(200, leggi(os.path.join(QUI, "style.css")), "text/css; charset=utf-8")
        if percorso == "/logo.svg":
            return self.rispondi(200, leggi(os.path.join(QUI, "logo.svg")), "image/svg+xml")
        s = self.pannello.sessione(cookie(self.headers.get("Cookie"), "eduwisp-management"))
        if percorso == "/accesso":
            if s:
                return self.vai("/")
            csrf = secrets.token_urlsafe(24)
            fatto = "Fatto. Entra con la nuova password e il codice dell'app." if "fatto" in urllib.parse.urlsplit(self.path).query else ""
            return self.rispondi(200, self.con_csrf(pagina_accesso(messaggio=fatto), csrf),
                                 extra=[("Set-Cookie", f"eduwisp-csrf={csrf}; Path=/; Secure; HttpOnly; SameSite=Strict")])
        if percorso == "/qr.svg":
            if not s or not s.get("segreto_2fa"):
                return self.vai("/sicurezza" if s else "/accesso")
            conf = self.pannello.conf
            return self.rispondi(200, qr_svg(uri_totp(s["utente"], s["segreto_2fa"], conf.get("nome") or socket.getfqdn())), "image/svg+xml")
        if percorso == "/sicurezza":
            if not s:
                return self.vai("/accesso")
            attivo = bool(self.pannello.utenti.get(s["utente"], {}).get("totp"))
            return self.rispondi(200, self.con_csrf(pagina_sicurezza(attivo, s.get("segreto_2fa", ""), s["utente"]), s["csrf"]))
        if percorso == "/certificato":
            if not s:
                return self.vai("/accesso")
            conf = self.pannello.conf
            info = certificato(conf.get("sito", ""))
            return self.rispondi(200, self.con_csrf(pagina_certificato(info, bool(conf.get("sito")), s["utente"]), s["csrf"]))
        if percorso == "/proxy":
            if not s:
                return self.vai("/accesso")
            proxy, siti = siti_proxy()
            if not proxy:
                return self.rispondi(404, "Pagina inesistente.", "text/plain; charset=utf-8")
            return self.rispondi(200, self.con_csrf(pagina_proxy(siti, s["utente"]), s["csrf"]))
        if percorso != "/":
            return self.rispondi(404, "Pagina inesistente.", "text/plain; charset=utf-8")
        if not s:
            return self.vai("/accesso")
        self.rispondi(200, self.con_csrf(pagina_stato(stato(self.pannello.conf), s["utente"]), s["csrf"]))

    def modulo(self, massimo=CORPO_MASSIMO):
        try:
            lunghezza = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            lunghezza = -1
        if not 0 <= lunghezza <= massimo:
            return None
        return {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(lunghezza).decode("utf-8", "replace")).items()}

    def stessa_origine(self):
        # La difesa vera contro il CSRF è il token (cookie + campo del modulo). L'origine è un
        # controllo in più: alcuni browser di telefono non mandano Origin (o mandano "null") per
        # un invio dalla stessa pagina. Un attacco cross-site il browser lo marca sempre con Origin,
        # quindi un'origine assente non è una richiesta ostile: la si accetta e vale il token.
        host = self.headers.get("Host", "")
        origine = self.headers.get("Origin")
        if origine in (None, "", "null"):
            origine = self.headers.get("Referer", "")
        if not origine:
            return True
        return bool(host) and urllib.parse.urlsplit(origine).netloc == host

    def valida_cert(self, dati):
        metodo = dati.get("metodo", "")
        if metodo not in ("carica", "http01", "dns01", "rinnova"):
            return "Scegli un'operazione valida."
        if metodo == "carica":
            if "BEGIN CERTIFICATE" not in dati.get("cert", ""):
                return "Incolla il certificato completo (catena) in formato PEM."
            if "PRIVATE KEY" not in dati.get("key", ""):
                return "Incolla la chiave privata in formato PEM."
        if metodo in ("http01", "dns01") and not EMAIL_RE.fullmatch(dati.get("email", "").strip()):
            return "Scrivi un'email valida per gli avvisi di scadenza."
        if metodo == "dns01":
            if dati.get("provider", "") not in PROVIDER_DNS:
                return "Scegli il provider DNS."
            if not dati.get("credenziali", "").strip() and not os.path.exists(DNS_INI):
                return "Mancano le credenziali del provider DNS."
        return ""

    def invia_cert(self, req):
        """Scrive la richiesta per il worker root (atomica); toglie prima un esito vecchio."""
        try:
            os.unlink(RISULTATO_CERT)
        except OSError:
            pass
        tmp = RICHIESTA_CERT + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(req, f)
        os.replace(tmp, RICHIESTA_CERT)

    def attendi_cert(self, ident):
        scadenza = time.time() + ATTESA_CERT
        while time.time() < scadenza:
            try:
                with open(RISULTATO_CERT) as f:
                    r = json.load(f)
                if str(r.get("id")) == ident:
                    return bool(r.get("ok")), str(r.get("messaggio", ""))
            except (OSError, ValueError):
                pass
            time.sleep(1)
        return False, "L'operazione non ha ancora risposto. Ricarica la pagina tra poco per vedere il certificato."

    def valida_proxy(self, dati, siti):
        return nuovo_elenco(dati, siti)


    def invia_proxy(self, req):
        """Scrive la richiesta per il worker root e aspetta l'esito."""
        try:
            os.unlink(RISULTATO_PROXY)
        except OSError:
            pass
        tmp = RICHIESTA_PROXY + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(req, f)
        os.replace(tmp, RICHIESTA_PROXY)
        scadenza = time.time() + ATTESA_PROXY
        while time.time() < scadenza:
            try:
                with open(RISULTATO_PROXY) as f:
                    r = json.load(f)
                if str(r.get("id")) == str(req["id"]):
                    return bool(r.get("ok")), str(r.get("messaggio", ""))
            except (OSError, ValueError):
                pass
            time.sleep(1)
        return False, "L'operazione non ha ancora risposto. Ricarica la pagina tra poco."

    def do_POST(self):
        if not self.controlla_rete():
            return
        percorso = urllib.parse.urlsplit(self.path).path
        dati = self.modulo(65536 if percorso in ("/certificato", "/proxy") else CORPO_MASSIMO)
        if dati is None or not self.stessa_origine():
            self.close_connection = True
            return self.rispondi(400, "Richiesta non valida.", "text/plain; charset=utf-8")
        if percorso == "/accesso":
            atteso = cookie(self.headers.get("Cookie"), "eduwisp-csrf")
            if not atteso or not hmac.compare_digest(atteso, dati.get("csrf", "")):
                return self.vai("/accesso")
            token, errore = self.pannello.accedi(dati.get("utente", "").strip(), dati.get("password", ""),
                                                 dati.get("codice", "").strip(), self.ip())
            if not token:
                csrf = secrets.token_urlsafe(24)
                return self.rispondi(200, self.con_csrf(pagina_accesso(errore), csrf),
                                     extra=[("Set-Cookie", f"eduwisp-csrf={csrf}; Path=/; Secure; HttpOnly; SameSite=Strict")])
            return self.vai("/", extra=[("Set-Cookie", f"eduwisp-management={token}; Path=/; Secure; HttpOnly; SameSite=Strict"),
                                        ("Set-Cookie", "eduwisp-csrf=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0")])
        if percorso == "/sicurezza":
            token = cookie(self.headers.get("Cookie"), "eduwisp-management")
            s = self.pannello.sessione(token)
            if not s or not hmac.compare_digest(s["csrf"], dati.get("csrf", "")):
                return self.vai("/accesso")
            azione = dati.get("azione", "")
            if azione == "avvia":
                self.pannello.avvia_2fa(token)
                return self.vai("/sicurezza")
            if azione == "conferma":
                errore = self.pannello.attiva_2fa(token, dati.get("codice", "").strip(), self.ip())
                attivo = bool(self.pannello.utenti.get(s["utente"], {}).get("totp"))
                msg = "Verifica in due passaggi attivata." if attivo and not errore else ""
                return self.rispondi(200, self.con_csrf(pagina_sicurezza(attivo, s.get("segreto_2fa", ""), s["utente"], msg, errore), s["csrf"]))
            if azione == "disattiva":
                self.pannello.disattiva_2fa(token, self.ip())
                return self.rispondi(200, self.con_csrf(pagina_sicurezza(False, "", s["utente"], "Verifica in due passaggi disattivata."), s["csrf"]))
            return self.vai("/sicurezza")
        if percorso == "/esci":
            token = cookie(self.headers.get("Cookie"), "eduwisp-management")
            s = self.pannello.sessione(token)
            if s and hmac.compare_digest(s["csrf"], dati.get("csrf", "")):
                self.pannello.esci(token)
                registra(f"uscita utente={s['utente']!r} da {self.ip()}")
            return self.vai("/accesso", extra=[("Set-Cookie", "eduwisp-management=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0")])
        if percorso == "/certificato":
            token = cookie(self.headers.get("Cookie"), "eduwisp-management")
            s = self.pannello.sessione(token)
            if not s or not hmac.compare_digest(s["csrf"], dati.get("csrf", "")):
                return self.vai("/accesso")
            conf = self.pannello.conf
            utente = s["utente"]
            errore = self.valida_cert(dati)
            if errore:
                info = certificato(conf.get("sito", ""))
                return self.rispondi(200, self.con_csrf(pagina_certificato(info, bool(conf.get("sito")), utente, errore=errore), s["csrf"]))
            metodo = dati["metodo"]
            req = {"id": secrets.token_urlsafe(12), "metodo": metodo}
            if metodo == "carica":
                req["cert"] = dati.get("cert", ""); req["key"] = dati.get("key", "")
            if metodo in ("http01", "dns01"):
                req["email"] = dati.get("email", "").strip()
            if metodo == "dns01":
                req["provider"] = dati.get("provider", ""); req["credenziali"] = dati.get("credenziali", "")
            registra(f"certificato: {metodo} richiesto da utente={utente!r} da {self.ip()}")
            self.invia_cert(req)
            ok, messaggio = self.attendi_cert(req["id"])
            registra(f"certificato: {metodo} esito={'ok' if ok else 'errore'}: {messaggio}")
            info = certificato(conf.get("sito", ""))
            campi = {"messaggio": messaggio} if ok else {"errore": messaggio}
            return self.rispondi(200, self.con_csrf(pagina_certificato(info, bool(conf.get("sito")), utente, **campi), s["csrf"]))
        if percorso == "/proxy":
            token = cookie(self.headers.get("Cookie"), "eduwisp-management")
            s = self.pannello.sessione(token)
            if not s or not hmac.compare_digest(s["csrf"], dati.get("csrf", "")):
                return self.vai("/accesso")
            proxy, siti = siti_proxy()
            if not proxy:
                return self.rispondi(404, "Pagina inesistente.", "text/plain; charset=utf-8")
            utente = s["utente"]
            errore, nuovi = self.valida_proxy(dati, siti)
            if errore:
                return self.rispondi(200, self.con_csrf(pagina_proxy(siti, utente, errore=errore), s["csrf"]))
            registra(f"proxy: {dati.get('azione')} richiesto da utente={utente!r} da {self.ip()}")
            ok, messaggio = self.invia_proxy({"id": secrets.token_urlsafe(12), "siti": nuovi})
            registra(f"proxy: esito={'ok' if ok else 'errore'}: {messaggio}")
            _, siti = siti_proxy()
            campi = {"messaggio": messaggio} if ok else {"errore": messaggio}
            return self.rispondi(200, self.con_csrf(pagina_proxy(siti, utente, **campi), s["csrf"]))
        self.rispondi(404, "Pagina inesistente.", "text/plain; charset=utf-8")


class Server(http.server.ThreadingHTTPServer):
    """La cifratura TLS si negozia nel thread della connessione: un client lento non blocca gli altri."""
    address_family = socket.AF_INET6
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, indirizzo, gestore, contesto):
        self.contesto = contesto
        super().__init__(indirizzo, gestore)

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()

    def finish_request(self, request, client_address):
        request.settimeout(20)
        try:
            tls = self.contesto.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        try:
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            try:
                tls.close()
            except OSError:
                pass


def carica_json(percorso, predefinito):
    testo = leggi(percorso)
    return json.loads(testo) if testo.strip() else predefinito


def serve():
    conf = carica_json(CONF, {})
    if not reti(conf):
        sys.exit("Nessuna rete di gestione in " + CONF + ": il pannello non parte.")
    utenti = carica_json(UTENTI, {})
    contesto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contesto.minimum_version = ssl.TLSVersion.TLSv1_2
    contesto.load_cert_chain(TLS_CERT, TLS_CHIAVE)
    Richiesta.pannello = Pannello(conf, utenti)
    porta = int(conf.get("porta", 9443))
    server = Server(("::", porta), Richiesta, contesto)
    registra(f"pannello di gestione sulla porta {porta}, reti ammesse: {', '.join(conf['reti'])}; utenti: {len(utenti)}")
    server.serve_forever()


# --- amministrazione da terminale (root) ----------------------------------------------------------
def salva_utenti(utenti):
    tmp = UTENTI + ".nuovo"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(utenti, f, indent=1)
    if os.geteuid() == 0:  # da terminale; il servizio scrive già come proprietario
        try:
            shutil.chown(tmp, UTENTE_SERVIZIO, UTENTE_SERVIZIO)
        except LookupError:
            pass
    os.replace(tmp, UTENTI)


def ricarica():
    subprocess.run(["systemctl", "try-restart", "eduwisp-management.service"], check=False)


def aggiungi(nome):
    if not nome_valido(nome):
        sys.exit("Nome: lettere minuscole, numeri, punto, trattino; da 2 a 32 caratteri, inizia con una lettera.")
    utenti = carica_json(UTENTI, {})
    if nome in utenti:
        sys.exit(f"L'utente {nome} esiste già.")
    while True:
        p1 = getpass.getpass("Password del pannello (almeno 12 caratteri): ")
        errore = password_debole(p1, getpass.getpass("Ripeti: "))
        if not errore:
            break
        print(errore)
    segreto = segreto_totp()
    conf = carica_json(CONF, {})
    uri = uri_totp(nome, segreto, conf.get("nome") or socket.getfqdn())
    print("\nApri l'app di autenticazione (per esempio Aegis, FreeOTP, Google Authenticator) e inquadra il QR:\n")
    if shutil.which("qrencode"):
        subprocess.run(["qrencode", "-t", "ansiutf8", "-m", "2", uri], check=False)
    print(f"Oppure inserisci a mano la chiave: {segreto}\n")
    for _ in range(5):
        if passo_totp_valido(segreto, input("Codice a 6 cifre mostrato dall'app: ").strip()) is not None:
            break
        print("Codice non valido: controlla che l'ora del telefono sia giusta e riprova.")
    else:
        sys.exit("Utente non creato.")
    utenti[nome] = {"password": impronta_password(p1), "totp": segreto, "creato": time.strftime("%Y-%m-%d %H:%M")}
    salva_utenti(utenti)
    ricarica()
    registra(f"utente del pannello creato: {nome}")
    print(f"Utente {nome} creato.")


def iniziale(nome):
    """Dall'installatore: la password arriva su stdin, mai sulla riga di comando."""
    if not nome_valido(nome):
        sys.exit("Nome non valido.")
    password = sys.stdin.readline().rstrip("\n")
    if len(password) < 12:
        sys.exit("Password troppo corta.")
    utenti = carica_json(UTENTI, {})
    utenti[nome] = {"password": impronta_password(password), "totp": "",
                    "creato": time.strftime("%Y-%m-%d %H:%M")}
    salva_utenti(utenti)


def elimina(nome):
    utenti = carica_json(UTENTI, {})
    if utenti.pop(nome, None) is None:
        sys.exit(f"L'utente {nome} non esiste.")
    salva_utenti(utenti)
    ricarica()
    print(f"Utente {nome} eliminato.")


def certificato_pannello():
    os.makedirs(CARTELLA, mode=0o755, exist_ok=True)
    if not os.path.exists(TLS_CHIAVE):
        nome = carica_json(CONF, {}).get("nome") or socket.getfqdn()
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-days", "3650", "-keyout", TLS_CHIAVE, "-out", TLS_CERT, "-subj", f"/CN={nome}",
                        "-addext", f"subjectAltName=DNS:{nome}"], check=True, capture_output=True)
        os.chmod(TLS_CHIAVE, 0o600)
        os.chmod(TLS_CERT, 0o644)
        try:
            shutil.chown(TLS_CHIAVE, UTENTE_SERVIZIO, UTENTE_SERVIZIO)
        except (LookupError, PermissionError):
            pass
    r = subprocess.run(["openssl", "x509", "-in", TLS_CERT, "-noout", "-fingerprint", "-sha256"], capture_output=True, text=True, check=True)
    print(r.stdout.strip().split("=", 1)[1])


def main(args):
    if args[:1] == ["serve"]:
        return serve()
    if os.geteuid():
        sys.exit("Serve root.")
    os.umask(0o077)
    if args[:1] == ["certificato"]:
        return certificato_pannello()
    if args[:2] == ["utente", "aggiungi"] and len(args) == 3:
        return aggiungi(args[2])
    if args[:2] == ["utente", "iniziale"] and len(args) == 3:
        return iniziale(args[2])
    if args[:2] == ["utente", "elimina"] and len(args) == 3:
        return elimina(args[2])
    if args[:2] == ["utente", "elenco"]:
        for nome, d in sorted(carica_json(UTENTI, {}).items()):
            print(f"{nome}\tcreato {d.get('creato', '?')}")
        return None
    sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nInterrotto.")
