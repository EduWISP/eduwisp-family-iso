# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Controllo delle risposte, senza grafica: ogni funzione restituisce il messaggio di errore o ""."""

import ipaddress
import json
import re

NOME = re.compile(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def accessi(r):
    """Dove accedere e con quali credenziali, a fine installazione: una voce per componente
    installato (anche più d'una), più il pannello di gestione. Usata dalla schermata finale e dal
    file delle credenziali."""
    comp = r.get("componenti", "").split()
    ip = r.get("ip", "").split("/")[0]
    utente, password = r.get("utente", "admin"), r.get("password", "")
    righe = []
    if "school" in comp and r.get("sito_scuola"):
        righe.append(f"Scuola — https://{r['sito_scuola']}")
    if "family" in comp and r.get("sito_famiglia"):
        righe.append(f"Famiglia — https://{r['sito_famiglia']}")
    if righe:
        righe.append(f"    accesso: utente «{utente}», password «{password}»")
    righe.append(f"Pannello di gestione — https://{ip}:9443")
    righe.append("    accesso: utente «admin», con la password di root scelta qui")
    return righe

METODI_TLS = ("autofirmato", "carica", "http01", "dns01")
PROVIDER_DNS = ("rfc2136", "cloudflare", "route53", "google", "desec", "infomaniak")

def _ip(testo):
    try:
        return ipaddress.IPv4Address(testo)
    except ValueError:
        return None


def rete(r):
    try:
        i = ipaddress.IPv4Interface(r["ip"])
    except ValueError:
        i = None
    if i is None or "/" not in r["ip"] or i.network.prefixlen > 30 or i.network.prefixlen < 8:
        return "Indirizzo IP: scrivilo con la maschera, per esempio 192.168.1.29/24."
    if i.ip in (i.network.network_address, i.network.broadcast_address):
        return "Indirizzo IP: questo è l'indirizzo della rete, non di un server."
    # Il proxy ha una seconda scheda (WAN): là sta l'indirizzo pubblico e il gateway di default;
    # la LAN resta rete locale senza gateway proprio.
    proxy = "proxy" in r.get("componenti", "").split()
    if proxy:
        try:
            w = ipaddress.IPv4Interface(r.get("ip_wan", ""))
        except ValueError:
            w = None
        if w is None or "/" not in r.get("ip_wan", "") or w.network.prefixlen > 30 or w.network.prefixlen < 8:
            return "Indirizzo IP pubblico (WAN): scrivilo con la maschera, per esempio 203.0.113.10/29."
        if w.ip in (w.network.network_address, w.network.broadcast_address):
            return "Indirizzo IP pubblico (WAN): questo è l'indirizzo della rete, non di un server."
        if w.network.overlaps(i.network):
            return "Le reti locale (LAN) e pubblica (WAN) non possono sovrapporsi."
    # Gateway: nessun vincolo sulla sottorete. Topologie diverse (per esempio un host che
    # instrada anche il blocco pubblico) usano un gateway fuori dalle reti della macchina;
    # chiediamo solo che sia un indirizzo valido e diverso dai propri.
    g = _ip(r["gateway"])
    if g is None or g in (i.ip,) or (proxy and g == w.ip):
        return "Gateway: scrivi un indirizzo IP valido, per esempio 192.168.1.1."
    dns = r["dns"].split()
    if not dns or any(_ip(d) is None for d in dns):
        return "DNS: scrivi uno o più indirizzi IP, separati da spazi."
    return ""


COMPONENTI = ("school", "family", "proxy", "backup")


def componenti(r):
    """Cosa installa questa macchina. Scuola e Famiglia stanno insieme (server app, multi-istanza);
    Proxy e Backup vanno su una macchina dedicata, ciascuno da solo (ADR-0024, ADR-0036)."""
    c = r.get("componenti", "").split()
    if not c or any(x not in COMPONENTI for x in c):
        return "Scegli almeno un componente da installare."
    s = set(c)
    if "backup" in s and s != {"backup"}:
        return "Il Backup va su una macchina dedicata: installalo da solo."
    if "proxy" in s and s & {"school", "family"}:
        return "Il Proxy va su una macchina dedicata: installalo da solo."
    return ""


def _dominio(nome, valore):
    if not NOME.fullmatch(valore) or len(valore) > 253:
        return f"Dominio {nome}: scrivilo completo e in minuscolo, per esempio {nome}.example.org."
    return ""


def sito(r):
    # Nome (FQDN) del server: usato per hostname, rete e certificato.
    if not NOME.fullmatch(r["sito"]) or len(r["sito"]) > 253:
        return "Nome del server: scrivilo completo e in minuscolo, per esempio eduwisp.example.org."
    if r["esposizione"] not in ("pubblico", "proxy", "interna"):
        return "Scegli come si raggiunge il server."
    if r["esposizione"] == "proxy" and (_ip(r["proxy"]) is None or r["proxy"] == r["ip"].split("/")[0]):
        return "Reverse proxy: scrivi il suo indirizzo IP, diverso da quello di questo server."
    c = set(r.get("componenti", "").split())
    if "school" in c and (e := _dominio("scuola", r.get("sito_scuola", ""))):
        return e
    if "family" in c and (e := _dominio("famiglia", r.get("sito_famiglia", ""))):
        return e
    if "school" in c and "family" in c and r.get("sito_scuola") == r.get("sito_famiglia"):
        return "Scuola e Famiglia devono avere due domini diversi."
    return ""


def parse_siti(testo):
    """Converte il testo del passo Server in lista di siti, una riga per sito:
    «nome indirizzo porta domini». I domini possono essere separati da spazi o da virgole:
    tutti i campi dopo la porta sono domini."""
    siti = []
    for riga in testo.split("\n"):
        parti = riga.split()
        if len(parti) < 4:
            continue
        nome, indirizzo, porta = parti[0], parti[1], parti[2]
        domini = [d for p in parti[3:] for d in p.split(",") if d]
        siti.append({"name": nome, "address": indirizzo,
                     "port": int(porta) if porta.isdecimal() else porta, "domains": domini})
    return siti


def proxy_siti(r):
    """Siti pubblicati dal Proxy: ogni backend con nome, indirizzo, porta e domini (unici)."""
    if "proxy" not in r.get("componenti", "").split():
        return ""
    try:
        siti = json.loads(r.get("rp_sites", "") or "[]")
    except ValueError:
        return "Siti del proxy: elenco non valido."
    if not siti:
        return "Proxy: aggiungi almeno un sito da pubblicare (nome, indirizzo, domini)."
    domini = []
    for s in siti:
        if not s.get("name") or _ip(s.get("address", "")) is None or not s.get("domains"):
            return "Proxy: ogni sito vuole nome, indirizzo IP e almeno un dominio."
        if not 1 <= int(s.get("port", 8443)) <= 65535:
            return "Proxy: la porta di un sito non è valida."
        domini += s["domains"]
    if len(domini) != len(set(domini)):
        return "Proxy: lo stesso dominio è su più siti."
    return ""


def accesso(r):
    try:
        n = ipaddress.IPv4Network(r["amministrazione"])
    except ValueError:
        n = None
    if n is None or n.prefixlen < 8:
        return "Rete di amministrazione: per esempio 192.168.1.0/24."
    if not r["porta"].isdecimal() or not 1 <= int(r["porta"]) <= 65535 or int(r["porta"]) in (80, 443, 8443):
        return "Porta SSH: un numero da 1 a 65535, diverso da 80, 443 e 8443."
    return ""


def tang(r):
    """Apertura dei dati all'avvio: TPM di questo server, servizio Tang nella rete interna o a mano."""
    apertura = r.get("apertura", "tang" if r.get("tang", "").strip() else "mano")
    if apertura not in ("tpm", "tang", "mano"):
        return "Apertura dei dati: scegli TPM, servizio Tang oppure a mano."
    if apertura != "tang":
        return ""
    t = r.get("tang", "").strip()
    if not t:
        return "Servizio Tang: scrivi http://IP:porta, per esempio http://192.168.1.28:7500, oppure scegli un altro modo."
    m = re.fullmatch(r"http://([0-9.]+):([0-9]{1,5})", t)
    if not m or _ip(m[1]) is None or not 1 <= int(m[2]) <= 65535:
        return "Servizio Tang: scrivi http://IP:porta, per esempio http://192.168.1.28:7500."
    try:
        rete = ipaddress.IPv4Interface(r["ip"]).network
    except ValueError:
        return ""
    if ipaddress.IPv4Address(m[1]) not in rete:
        return "Servizio Tang: deve stare nella stessa rete del server, che all'avvio non ha ancora il gateway."
    return ""


def amministratore(r):
    if not EMAIL.fullmatch(r["email"]):
        return "Email non valida."
    if not re.fullmatch(r"[a-z][a-z0-9._-]{2,30}", r["utente"]):
        return "Nome utente: da 3 a 31 caratteri, lettere minuscole, numeri, punto e trattini."
    for campo, nome in (("password", "EduWISP"), ("root", "root")):
        if len(r[campo]) < 12:
            return f"Password di {nome}: almeno 12 caratteri."
        if r[campo] != r[campo + "2"]:
            return f"Le due password di {nome} sono diverse."
    if r["password"] == r["root"]:
        return "Usa due password diverse per EduWISP e per root."
    return ""


def certificato(r):
    """Come ottenere il certificato HTTPS dei server applicativi (Scuola/Famiglia)."""
    c = set(r.get("componenti", "").split())
    if not (c & {"school", "family"}):
        return ""
    m = r.get("tls_metodo", "autofirmato")
    if m not in METODI_TLS:
        return "Scegli come ottenere il certificato HTTPS."
    if m == "autofirmato":
        return ""
    if m == "carica":
        if "BEGIN CERTIFICATE" not in r.get("tls_cert", ""):
            return "Certificato: incolla il certificato completo (catena, formato PEM)."
        if "PRIVATE KEY" not in r.get("tls_key", ""):
            return "Chiave privata: incolla la chiave (formato PEM)."
        return ""
    if not EMAIL.fullmatch(r.get("acme_email", "")):
        return "Let's Encrypt: scrivi un'email valida per gli avvisi di scadenza."
    if m == "http01":
        if r.get("esposizione") == "proxy":
            return "HTTP-01 non funziona dietro un reverse proxy: usa DNS-01 o carica un certificato."
        if r.get("esposizione") == "interna":
            return "HTTP-01 richiede che il server sia raggiungibile da Internet: usa DNS-01 o carica un certificato."
        return ""
    # dns01
    if r.get("dns_provider", "") not in PROVIDER_DNS:
        return "DNS-01: scegli il provider DNS."
    if not r.get("dns_credenziali", "").strip():
        return "DNS-01: incolla le credenziali del provider (vedi l'aiuto del campo)."
    return ""


def disco(r):
    return "" if r.get("disco", "").startswith("/dev/") else "Scegli un disco."


def rete_di(ip):
    """Rete di amministrazione proposta a partire dall'indirizzo del server."""
    try:
        return str(ipaddress.IPv4Interface(ip).network)
    except ValueError:
        return ""
