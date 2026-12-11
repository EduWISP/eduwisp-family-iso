# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Controllo delle risposte, senza grafica: ogni funzione restituisce il messaggio di errore o ""."""

import ipaddress
import re

NOME = re.compile(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")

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
    g = _ip(r["gateway"])
    if g is None or g not in i.network or g == i.ip:
        return "Gateway: deve essere un altro indirizzo della stessa rete."
    dns = r["dns"].split()
    if not dns or any(_ip(d) is None for d in dns):
        return "DNS: scrivi uno o più indirizzi IP, separati da spazi."
    return ""


def sito(r):
    if not NOME.fullmatch(r["sito"]) or len(r["sito"]) > 253:
        return "Dominio: scrivilo completo e in minuscolo, per esempio family.example.org."
    if r["esposizione"] not in ("pubblico", "proxy", "interna"):
        return "Scegli come si raggiunge il server."
    if r["esposizione"] == "proxy" and (_ip(r["proxy"]) is None or r["proxy"] == r["ip"].split("/")[0]):
        return "Reverse proxy: scrivi il suo indirizzo IP, diverso da quello di questo server."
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
    if not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", r["email"]):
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


def disco(r):
    return "" if r.get("disco", "").startswith("/dev/") else "Scegli un disco."


def rete_di(ip):
    """Rete di amministrazione proposta a partire dall'indirizzo del server."""
    try:
        return str(ipaddress.IPv4Interface(ip).network)
    except ValueError:
        return ""
