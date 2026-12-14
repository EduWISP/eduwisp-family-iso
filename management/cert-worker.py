#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Worker root dei certificati (ADR-0033): applica le richieste del pannello di gestione.

Il pannello web gira senza privilegi e scrive /etc/eduwisp-management/cert-request.json;
una path-unit systemd avvia questo worker come root. Qui si fa SOLO certificati del sito:
nessun dato personale. I domini NON vengono dalla richiesta ma letti da nginx, così una
richiesta non puo chiedere certificati per domini arbitrari.
"""
import glob
import json
import os
import re
import subprocess
import sys
import time

CARTELLA = "/etc/eduwisp-management"
RICHIESTA = CARTELLA + "/cert-request.json"
RISULTATO = CARTELLA + "/cert-result.json"
CERT = "/etc/ssl/eduwisp"
DNS_INI = "/etc/letsencrypt/eduwisp-dns.ini"
METODI = {"carica", "http01", "dns01", "rinnova"}
PROVIDER = {"rfc2136", "cloudflare", "route53", "google", "desec", "infomaniak"}


def esito(ident, ok, messaggio):
    tmp = RISULTATO + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "w") as f:
        json.dump({"id": ident, "ok": ok, "messaggio": messaggio, "quando": int(time.time())}, f)
    os.replace(tmp, RISULTATO)


def nginx_dump():
    return subprocess.run(["nginx", "-T"], capture_output=True, text=True).stdout


def sito():
    """Domini e percorsi del certificato, letti dalla configurazione viva di nginx."""
    dump = nginx_dump()
    domini = []
    for m in re.finditer(r"server_name\s+([^;]+);", dump):
        toks = [t for t in m.group(1).split() if t and t != "_"]
        if toks:
            domini = toks
            break
    pem = (re.search(r"\bssl_certificate\s+(\S+);", dump) or [None, ""])[1]
    key = (re.search(r"\bssl_certificate_key\s+(\S+);", dump) or [None, ""])[1]
    return domini, pem, key


def punta_nginx(pem, key):
    """Fa puntare ssl_certificate(_key) del sito a pem/key (una tantum quando cambia metodo)."""
    cambiato = False
    for f in glob.glob("/etc/nginx/sites-enabled/*.conf") + glob.glob("/etc/nginx/sites-available/*.conf"):
        s = open(f).read()
        n = re.sub(r"(\bssl_certificate\s+)\S+;", lambda m: m.group(1) + pem + ";", s)
        n = re.sub(r"(\bssl_certificate_key\s+)\S+;", lambda m: m.group(1) + key + ";", n)
        if n != s:
            open(f, "w").write(n)
            cambiato = True
    return cambiato


def ricarica_nginx():
    subprocess.run(["nginx", "-t"], check=True, capture_output=True)
    subprocess.run(["systemctl", "reload", "nginx"], check=True)


def hook_rinnovo():
    d = "/etc/letsencrypt/renewal-hooks/deploy"
    os.makedirs(d, exist_ok=True)
    with open(os.open(d + "/10-eduwisp.sh", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o755), "w") as f:
        f.write("#!/bin/sh\nsystemctl reload nginx 2>/dev/null || true\n")


def certbot(args):
    r = subprocess.run(["certbot"] + args, capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "certbot non riuscito")


def applica(req):
    metodo = req.get("metodo", "")
    if metodo not in METODI:
        raise RuntimeError("metodo sconosciuto")
    domini, pem_ora, _ = sito()
    if not domini:
        raise RuntimeError("non trovo il dominio del sito in nginx")
    primario = domini[0]
    args_d = []
    for d in domini:
        args_d += ["-d", d]
    live = f"/etc/letsencrypt/live/{primario}"

    if metodo == "carica":
        os.makedirs(CERT, exist_ok=True)
        with open(os.open(CERT + "/sito.pem", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "w") as f:
            f.write(req.get("cert", ""))
        with open(os.open(CERT + "/sito.key", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(req.get("key", ""))
        punta_nginx(CERT + "/sito.pem", CERT + "/sito.key")
        ricarica_nginx()
        return "Certificato caricato e attivo."

    if metodo == "rinnova":
        if "/letsencrypt/" not in pem_ora:
            raise RuntimeError("il rinnovo vale solo per Let's Encrypt")
        certbot(["renew", "--cert-name", primario, "--non-interactive"])
        ricarica_nginx()
        return "Certificato rinnovato."

    # http01 / dns01: emissione con Let's Encrypt (nginx è attivo)
    email = req.get("email", "")
    hook_rinnovo()
    base = ["certonly", "--non-interactive", "--agree-tos", "--key-type", "ecdsa",
            "-m", email, "--cert-name", primario] + args_d
    if metodo == "http01":
        os.makedirs("/var/www/html", exist_ok=True)
        certbot(["certonly", "--webroot", "-w", "/var/www/html", "--non-interactive", "--agree-tos",
                 "--key-type", "ecdsa", "-m", email, "--cert-name", primario] + args_d)
    else:
        prov = req.get("provider", "")
        if prov not in PROVIDER:
            raise RuntimeError("provider DNS sconosciuto")
        if req.get("credenziali", "").strip():
            os.makedirs("/etc/letsencrypt", exist_ok=True)
            with open(os.open(DNS_INI, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                f.write(req["credenziali"])
        if not os.path.exists(DNS_INI):
            raise RuntimeError("mancano le credenziali del provider DNS")
        certbot([f"--dns-{prov}", f"--dns-{prov}-credentials", DNS_INI,
                 f"--dns-{prov}-propagation-seconds", "60"] + base)
    if not os.path.exists(f"{live}/fullchain.pem"):
        raise RuntimeError("Let's Encrypt non ha prodotto il certificato")
    punta_nginx(f"{live}/fullchain.pem", f"{live}/privkey.pem")
    ricarica_nginx()
    return "Certificato Let's Encrypt emesso e attivo."


def main():
    try:
        with open(RICHIESTA) as f:
            req = json.load(f)
    except (OSError, ValueError):
        return 0
    finally:
        try:
            os.unlink(RICHIESTA)
        except OSError:
            pass
    ident = str(req.get("id", ""))
    try:
        esito(ident, True, applica(req))
    except Exception as exc:  # noqa: BLE001 - l'esito torna al pannello come messaggio
        esito(ident, False, str(exc) or "operazione non riuscita")
    return 0


if __name__ == "__main__":
    sys.exit(main())
