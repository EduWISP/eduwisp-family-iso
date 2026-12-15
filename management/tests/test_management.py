# SPDX-License-Identifier: AGPL-3.0-or-later
import base64
import http.client
import json
import os
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import eduwisp_management as G  # noqa: E402

SEGRETO = base64.b32encode(b"12345678901234567890").decode()


def test_totp_vettori_rfc6238():
    # RFC 6238, appendice B (SHA-1): le ultime 6 cifre dei codici a 8 cifre.
    assert G.codice_totp(SEGRETO, 59 // 30) == "287082"
    assert G.codice_totp(SEGRETO, 1111111109 // 30) == "081804"
    assert G.codice_totp(SEGRETO, 2000000000 // 30) == "279037"


def test_totp_finestra_e_riuso():
    adesso = 1111111109
    passo = G.passo_totp_valido(SEGRETO, "081804", adesso)
    assert passo == adesso // 30
    assert G.passo_totp_valido(SEGRETO, "081804", adesso, ultimo=passo) is None  # mai due volte lo stesso
    assert G.passo_totp_valido(SEGRETO, "081804", adesso + 30) == passo           # un passo di tolleranza
    assert G.passo_totp_valido(SEGRETO, "081804", adesso + 120) is None
    assert G.passo_totp_valido(SEGRETO, "12345", adesso) is None
    assert G.passo_totp_valido(SEGRETO, "", adesso) is None


def test_password():
    h = G.impronta_password("una-password-lunga")
    assert G.password_giusta("una-password-lunga", h)
    assert not G.password_giusta("una-password-lungA", h)
    assert not G.password_giusta("x", "rotta")
    assert G.password_debole("corta", "corta")
    assert G.password_debole("una-password-lunga", "altra-password-lunga")
    assert G.password_debole("aaaaaaaaaaaaaa", "aaaaaaaaaaaaaa")
    assert G.password_debole("una-password-lunga", "una-password-lunga") == ""


def test_rete_di_gestione():
    reti = G.reti({"reti": ["10.27.22.0/24", "fdd9:5aff:96d4::/64"]})
    assert G.ammesso("10.27.22.183", reti)
    assert G.ammesso("::ffff:10.27.22.183", reti)
    assert G.ammesso("fdd9:5aff:96d4::5", reti)
    assert not G.ammesso("194.28.98.62", reti)
    assert not G.ammesso("::ffff:8.8.8.8", reti)
    assert not G.ammesso("2a07:7e81:3f1c::28", reti)
    assert not G.ammesso("non-un-ip", reti)


def test_nomi():
    assert G.nome_valido("admin") and G.nome_valido("michele.s")
    assert not G.nome_valido("Admin") and not G.nome_valido("a") and not G.nome_valido("x;rm")


@pytest.fixture
def pannello(monkeypatch, tmp_path):
    monkeypatch.setattr(G, "UTENTI", str(tmp_path / "utenti.json"))
    utenti = {"admin": {"password": G.impronta_password("password-installatore"), "totp": ""},
              "michele": {"password": G.impronta_password("password-di-michele"), "totp": SEGRETO}}
    return G.Pannello({"reti": ["127.0.0.0/8"], "nome": "prova"}, utenti)


def test_accesso_con_codice(pannello):
    codice = G.codice_totp(SEGRETO, int(time.time() // 30))
    token, errore = pannello.accedi("michele", "password-di-michele", codice, "127.0.0.1")
    assert token and not errore and pannello.sessione(token)["segreto_2fa"] == ""
    # Lo stesso codice non vale una seconda volta.
    assert pannello.accedi("michele", "password-di-michele", codice, "127.0.0.2")[0] is None
    assert pannello.accedi("michele", "password-di-michele", "", "127.0.0.3")[0] is None
    assert pannello.accedi("michele", "sbagliata-sbagliata", codice, "127.0.0.4")[0] is None
    assert pannello.accedi("nessuno", "password-di-michele", codice, "127.0.0.5")[1] == "Utente, password o codice non validi."


def test_accesso_sola_password_senza_2fa(pannello):
    # 2FA facoltativo non attivo: si entra con la sola password, il codice è ignorato.
    token, errore = pannello.accedi("admin", "password-installatore", "", "127.0.0.1")
    assert token and not errore
    assert pannello.accedi("admin", "password-installatore", "000000", "127.0.0.2")[0]  # codice ininfluente
    assert pannello.accedi("admin", "sbagliata-sbagliata", "", "127.0.0.3")[0] is None


def test_attiva_e_disattiva_2fa(pannello):
    token, _ = pannello.accedi("admin", "password-installatore", "", "127.0.0.1")
    segreto = pannello.avvia_2fa(token)
    assert segreto and pannello.sessione(token)["segreto_2fa"] == segreto
    # Codice sbagliato: non attiva.
    assert "Codice" in pannello.attiva_2fa(token, "000000", "127.0.0.1")
    codice = G.codice_totp(segreto, int(time.time() // 30))
    assert pannello.attiva_2fa(token, codice, "127.0.0.1") == ""
    salvati = json.load(open(G.UTENTI))
    assert salvati["admin"]["totp"] == segreto and "da_completare" not in salvati["admin"]
    assert os.stat(G.UTENTI).st_mode & 0o077 == 0
    assert pannello.sessione(token)["segreto_2fa"] == ""
    # Ora l'accesso senza codice non basta più; con il codice sì.
    assert pannello.accedi("admin", "password-installatore", "", "127.0.0.4")[0] is None
    nuovo = G.codice_totp(segreto, int(time.time() // 30))
    token2, _ = pannello.accedi("admin", "password-installatore", nuovo, "127.0.0.5")
    assert token2
    # Disattivazione: si torna alla sola password.
    pannello.disattiva_2fa(token2, "127.0.0.5")
    assert json.load(open(G.UTENTI))["admin"]["totp"] == ""
    assert pannello.accedi("admin", "password-installatore", "", "127.0.0.6")[0]


def test_troppi_tentativi(pannello):
    for _ in range(G.TENTATIVI):
        pannello.accedi("michele", "sbagliata-sbagliata", "000000", "127.0.0.1")
    codice = G.codice_totp(SEGRETO, int(time.time() // 30))
    token, errore = pannello.accedi("michele", "password-di-michele", codice, "127.0.0.1")
    assert token is None and "Troppi" in errore


def test_sessione_scade(pannello, monkeypatch):
    codice = G.codice_totp(SEGRETO, int(time.time() // 30))
    token, _ = pannello.accedi("michele", "password-di-michele", codice, "127.0.0.1")
    pannello.sessioni[token]["ultima"] -= G.SESSIONE_INATTIVA + 1
    assert pannello.sessione(token) is None


def test_pagine_escapano(pannello):
    stato = {"nome": "<b>x</b>", "indirizzi": [], "sistema": "", "kernel": "", "acceso_da": "", "carico": "",
             "memoria": (0, 1), "secure_boot": "attivo", "tpm": "presente", "dati_aperti": False, "nota_dati": "<script>",
             "dischi": [], "servizi": [], "falliti": [], "backup": None, "certificato": None,
             "aggiornamenti": {"totale": 0, "sicurezza": 0, "riavvio": False}}
    testo = G.pagina_stato(stato, "michele")
    assert "<b>x</b>" not in testo and "<script>" not in testo and "CHIUSI" in testo


# --- prova dal vivo: TLS, rete, cookie, CSRF ---------------------------------------------------------
@pytest.fixture
def dal_vivo(tmp_path, monkeypatch):
    cert, chiave = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                    "-keyout", chiave, "-out", cert, "-subj", "/CN=prova"], check=True, capture_output=True)
    monkeypatch.setattr(G, "UTENTI", str(tmp_path / "utenti.json"))
    monkeypatch.setattr(G, "stato", lambda conf: {
        "nome": "prova", "indirizzi": [], "sistema": "", "kernel": "", "acceso_da": "", "carico": "", "memoria": (0, 1),
        "secure_boot": "attivo", "tpm": "presente", "dati_aperti": True, "nota_dati": "", "dischi": [], "servizi": [],
        "falliti": [], "backup": None, "certificato": None, "aggiornamenti": {"totale": 0, "sicurezza": 0, "riavvio": False}})
    contesto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contesto.load_cert_chain(cert, chiave)

    def avvia(reti):
        G.Richiesta.pannello = G.Pannello({"reti": reti, "nome": "prova"},
                                          {"admin": {"password": G.impronta_password("password-installatore"), "totp": ""}})
        server = G.Server(("::", 0), G.Richiesta, contesto)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server
    server = []
    yield lambda reti: server.append(avvia(reti)) or server[-1].server_address[1]
    for s in server:
        s.shutdown()


def chiedi(porta, metodo, percorso, corpo=None, cookie=""):
    c = http.client.HTTPSConnection("127.0.0.1", porta, context=ssl._create_unverified_context(), timeout=10)
    intestazioni = {"Host": f"127.0.0.1:{porta}", "Cookie": cookie}
    if corpo is not None:
        corpo = urllib.parse.urlencode(corpo)
        intestazioni.update({"Content-Type": "application/x-www-form-urlencoded", "Origin": f"https://127.0.0.1:{porta}"})
    c.request(metodo, percorso, corpo, intestazioni)
    r = c.getresponse()
    intestazioni = dict(r.getheaders())
    intestazioni["cookie-ricevuti"] = r.msg.get_all("Set-Cookie") or []
    return r.status, intestazioni, r.read().decode()


def biscotti(intestazioni):
    return "; ".join(v.split(";")[0] for v in intestazioni["cookie-ricevuti"])


def test_fuori_dalla_rete_di_gestione(dal_vivo):
    porta = dal_vivo(["10.27.22.0/24"])
    assert chiedi(porta, "GET", "/accesso")[0] == 403


def test_accesso_senza_origine(dal_vivo):
    # Alcuni browser di telefono non mandano Origin: l'accesso deve funzionare lo stesso (vale il CSRF).
    porta = dal_vivo(["127.0.0.0/8"])
    _, intestazioni, _ = chiedi(porta, "GET", "/accesso")
    csrf_cookie = biscotti(intestazioni)
    csrf = csrf_cookie.split("=", 1)[1]
    c = http.client.HTTPSConnection("127.0.0.1", porta, context=ssl._create_unverified_context(), timeout=10)
    corpo = urllib.parse.urlencode({"utente": "admin", "password": "password-installatore", "csrf": csrf})
    # Niente header Origin apposta.
    c.request("POST", "/accesso", corpo, {"Host": f"127.0.0.1:{porta}", "Cookie": csrf_cookie,
                                          "Content-Type": "application/x-www-form-urlencoded"})
    r = c.getresponse()
    assert r.status == 303 and r.getheader("Location") == "/"  # entrato, non "Richiesta non valida"
    # Con un Origin di un altro sito, invece, si rifiuta.
    _, intestazioni, _ = chiedi(porta, "GET", "/accesso")
    csrf_cookie = biscotti(intestazioni)
    c = http.client.HTTPSConnection("127.0.0.1", porta, context=ssl._create_unverified_context(), timeout=10)
    corpo = urllib.parse.urlencode({"utente": "admin", "password": "x", "csrf": csrf_cookie.split("=", 1)[1]})
    c.request("POST", "/accesso", corpo, {"Host": f"127.0.0.1:{porta}", "Cookie": csrf_cookie, "Origin": "https://cattivo.example",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    assert c.getresponse().status == 400


def test_percorso_completo(dal_vivo):
    porta = dal_vivo(["127.0.0.0/8"])
    codice, intestazioni, testo = chiedi(porta, "GET", "/")
    assert codice == 303 and intestazioni["Location"] == "/accesso"
    codice, intestazioni, testo = chiedi(porta, "GET", "/accesso")
    assert "default-src 'none'" in intestazioni["Content-Security-Policy"] and intestazioni["Cache-Control"] == "no-store"
    csrf_cookie = biscotti(intestazioni)
    assert "Secure" in intestazioni["Set-Cookie"] and "SameSite=Strict" in intestazioni["Set-Cookie"]
    csrf = csrf_cookie.split("=", 1)[1]
    # Senza il token CSRF giusto non si entra.
    codice, intestazioni, _ = chiedi(porta, "POST", "/accesso", {"utente": "admin", "password": "password-installatore", "csrf": "x"}, csrf_cookie)
    assert codice == 303 and intestazioni["Location"] == "/accesso" and "Set-Cookie" not in intestazioni
    codice, intestazioni, _ = chiedi(porta, "POST", "/accesso", {"utente": "admin", "password": "password-installatore", "csrf": csrf}, csrf_cookie)
    assert codice == 303 and intestazioni["Location"] == "/"
    sessione = [p for p in biscotti(intestazioni).split("; ") if p.startswith("eduwisp-management=")][0]
    # Niente cambio password forzato: si entra subito nello stato del server (2FA facoltativo).
    codice, _, testo = chiedi(porta, "GET", "/", cookie=sessione)
    assert codice == 200 and "Dati cifrati" in testo and 'href="/certificato"' in testo and 'href="/sicurezza"' in testo
    # Attivazione facoltativa del 2FA dalla scheda Sicurezza.
    s = G.Richiesta.pannello.sessione(sessione.split("=", 1)[1])
    codice, _, _ = chiedi(porta, "POST", "/sicurezza", {"azione": "avvia", "csrf": s["csrf"]}, sessione)
    assert codice == 303
    segreto = G.Richiesta.pannello.sessione(sessione.split("=", 1)[1])["segreto_2fa"]
    assert segreto and chiedi(porta, "GET", "/qr.svg", cookie=sessione)[0] == 200
    nuovo = G.codice_totp(segreto, int(time.time() // 30))
    codice, _, testo = chiedi(porta, "POST", "/sicurezza", {"azione": "conferma", "codice": nuovo, "csrf": s["csrf"]}, sessione)
    assert codice == 200 and "attivata" in testo
    # Da ora il codice serve davvero: si rientra con password e codice del passo successivo.
    _, intestazioni, _ = chiedi(porta, "GET", "/accesso")
    csrf_cookie = biscotti(intestazioni)
    dopo = G.codice_totp(segreto, int(time.time() // 30) + 1)
    codice, intestazioni, _ = chiedi(porta, "POST", "/accesso", {"utente": "admin", "password": "password-installatore", "codice": dopo,
                                                                "csrf": csrf_cookie.split("=", 1)[1]}, csrf_cookie)
    sessione = [p for p in biscotti(intestazioni).split("; ") if p.startswith("eduwisp-management=")][0]
    codice, _, testo = chiedi(porta, "GET", "/", cookie=sessione)
    assert codice == 200 and "Dati cifrati" in testo and 'href="/certificato"' in testo
    # La scheda del certificato si apre per una sessione valida.
    codice, _, testo = chiedi(porta, "GET", "/certificato", cookie=sessione)
    assert codice == 200 and "Certificato" in testo
    assert chiedi(porta, "GET", "/../etc/passwd", cookie=sessione)[0] == 404


def test_pagina_del_server_di_backup():
    stato = {"nome": "backup", "indirizzi": ["10.0.0.30"], "sistema": "", "kernel": "", "acceso_da": "", "carico": "",
             "memoria": (0, 1), "secure_boot": "attivo", "tpm": "assente", "cifrati": False, "dati_aperti": False, "nota_dati": "",
             "dischi": [{"punto": "/srv/borg", "totale": 100, "usato": 10, "libero": 90}], "servizi": [], "falliti": [],
             "backup": None, "con_sito": False, "certificato": None,
             "archivi": {"montato": True, "server": [{"nome": "family.example.org", "indirizzo": "10.0.0.29", "quota": "30G"}]},
             "aggiornamenti": {"totale": 0, "sicurezza": 0, "riavvio": False}}
    testo = G.pagina_stato(stato, "admin")
    assert "Archivi" in testo and "family.example.org" in testo
    assert "Dati cifrati" not in testo and "Certificato del sito" not in testo and "<h2>Backup</h2>" not in testo


def test_nuovo_elenco_aggiungi_e_normalizza():
    err, nuovi = G.nuovo_elenco(
        {"azione": "aggiungi", "name": "scuola", "domains": "Scuola.eduwisp.org, demo.eduwisp.org.",
         "address": "10.0.0.20", "port": "8443"}, [])
    assert err == ""
    assert nuovi[0]["domains"] == ["scuola.eduwisp.org", "demo.eduwisp.org"]
    assert nuovi[0]["port"] == 8443


def test_nuovo_elenco_rimuovi():
    siti = [{"name": "a", "domains": ["x.eduwisp.org"], "address": "h", "port": 8443}]
    err, nuovi = G.nuovo_elenco({"azione": "rimuovi", "name": "a"}, siti)
    assert err == "" and nuovi == []
    err, _ = G.nuovo_elenco({"azione": "rimuovi", "name": "ignoto"}, siti)
    assert err


@pytest.mark.parametrize("dati", [
    {"azione": "boh"},
    {"azione": "aggiungi", "name": "Scuola", "domains": "x.eduwisp.org", "address": "h"},   # maiuscole
    {"azione": "aggiungi", "name": "a", "domains": "", "address": "h"},                      # senza domini
    {"azione": "aggiungi", "name": "a", "domains": "senzapunto", "address": "h"},            # dominio non valido
    {"azione": "aggiungi", "name": "a", "domains": "x.eduwisp.org", "address": "h", "port": "0"},
    {"azione": "aggiungi", "name": "a", "domains": "x.eduwisp.org", "address": "spazio non valido"},
])
def test_nuovo_elenco_rifiuta(dati):
    err, _ = G.nuovo_elenco(dati, [])
    assert err


def test_nuovo_elenco_nome_e_dominio_unici():
    siti = [{"name": "a", "domains": ["x.eduwisp.org"], "address": "h", "port": 8443}]
    assert G.nuovo_elenco({"azione": "aggiungi", "name": "a", "domains": "y.eduwisp.org", "address": "h"}, siti)[0]
    assert G.nuovo_elenco({"azione": "aggiungi", "name": "b", "domains": "x.eduwisp.org", "address": "h"}, siti)[0]


def test_siti_proxy_assente(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "SITI_PROXY", str(tmp_path / "manca.json"))
    assert G.siti_proxy() == (False, [])


def test_siti_proxy_presente(tmp_path, monkeypatch):
    f = tmp_path / "sites.json"
    f.write_text(json.dumps([{"name": "a", "domains": ["x.eduwisp.org"], "address": "h", "port": 8443}]))
    monkeypatch.setattr(G, "SITI_PROXY", str(f))
    proxy, siti = G.siti_proxy()
    assert proxy and siti[0]["name"] == "a"
