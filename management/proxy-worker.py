#!/usr/bin/python3 -I
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno
#
# Worker root dei siti del proxy. Il pannello (senza privilegi) scrive la richiesta in
# /etc/eduwisp-management/proxy-request.json; questo worker, avviato da una path-unit, la applica:
# valida con il generatore del ruolo proxy, aggiorna la fonte unica, rigenera gli spezzoni nginx,
# controlla la configurazione e ricarica nginx. In caso di errore ripristina lo stato precedente.
# Scrive l'esito in proxy-result.json. Nessun dato personale (solo nomi di sito, domini, indirizzi).
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

CARTELLA = os.environ.get("EDUWISP_GESTIONE_CONF", "/etc/eduwisp-management")
RICHIESTA = CARTELLA + "/proxy-request.json"
RISULTATO = CARTELLA + "/proxy-result.json"
FONTE = "/etc/eduwisp-proxy/sites.json"
GEN = "/usr/lib/eduwisp-proxy/gen.py"


def carica_gen():
    spec = importlib.util.spec_from_file_location("gen", GEN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def esito(ident, ok, messaggio):
    tmp = RISULTATO + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "w") as f:
        json.dump({"id": ident, "ok": ok, "messaggio": messaggio}, f)
    os.replace(tmp, RISULTATO)


def scrivi_fonte(siti):
    tmp = FONTE + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "w") as f:
        json.dump(siti, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, FONTE)


def rigenera():
    subprocess.run(["/usr/bin/python3", "-I", GEN], check=True, capture_output=True, text=True)


def applica(req):
    gen = carica_gen()
    siti = gen.valida(req.get("siti", []))          # valida la fonte (nomi, domini unici, porte)
    try:
        with open(FONTE) as f:
            vecchi = f.read()
    except OSError:
        vecchi = None
    scrivi_fonte(siti)
    try:
        rigenera()
        subprocess.run(["nginx", "-t"], check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        if vecchi is not None:                       # ripristino lo stato precedente
            with open(FONTE, "w") as f:
                f.write(vecchi)
            rigenera()
        raise RuntimeError((exc.stderr or exc.stdout or "configurazione nginx non valida").strip())
    subprocess.run(["systemctl", "reload", "nginx"], check=True, capture_output=True, text=True)
    return f"Fatto. {len(siti)} siti pubblicati."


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
