# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import answers as R  # noqa: E402

BUONE = dict(
    componenti="school family", disco="/dev/vda", ip="192.168.1.29/24", gateway="192.168.1.1", dns="9.9.9.9 1.1.1.1",
    sito="eduwisp.example.org", sito_scuola="scuola.example.org", sito_famiglia="famiglia.example.org",
    esposizione="proxy", proxy="192.168.1.28",
    amministrazione="192.168.1.0/24", porta="2400", apertura="tang", tang="http://192.168.1.28:7500",
    email="admin@example.org", utente="admin",
    password="password-uno-1", password2="password-uno-1", root="password-due-2", root2="password-due-2",
)

PROXY = dict(BUONE, componenti="proxy", rp_sites=json.dumps([
    {"name": "scuola", "address": "10.0.0.19", "port": 8443, "domains": ["scuola.example.org"]}]))
BACKUP = dict(BUONE, componenti="backup")


def test_answers_buone():
    assert [f(BUONE) for f in (R.componenti, R.disco, R.rete, R.sito, R.accesso, R.tang, R.amministratore)] == [""] * 7
    assert R.tang({**BUONE, "apertura": "tpm", "tang": ""}) == ""
    assert R.tang({**BUONE, "apertura": "mano", "tang": ""}) == ""
    assert R.rete_di("192.168.1.29/24") == "192.168.1.0/24"


def test_componenti_e_per_componente():
    import json as _j
    assert R.componenti(BUONE) == "" and R.componenti(PROXY) == "" and R.componenti(BACKUP) == ""
    assert R.componenti({**BUONE, "componenti": ""})          # vuoto
    assert R.componenti({**BUONE, "componenti": "scuola"})    # nome inesistente
    assert R.componenti({**BUONE, "componenti": "proxy family"})  # proxy non è esclusivo
    assert R.componenti({**BUONE, "componenti": "backup school"})  # backup non è esclusivo
    # domini dei server app obbligatori e diversi
    assert R.sito({**BUONE, "sito_scuola": "nondominio"})
    assert R.sito({**BUONE, "sito_famiglia": ""})
    assert R.sito({**BUONE, "sito_scuola": "stesso.example.org", "sito_famiglia": "stesso.example.org"})
    # proxy: almeno un sito, con campi e domini unici
    assert R.proxy_siti({**PROXY, "rp_sites": "[]"})
    assert R.proxy_siti({**PROXY, "rp_sites": _j.dumps([{"name": "x", "address": "non-ip", "domains": ["a.org"]}])})
    assert R.proxy_siti({**PROXY, "rp_sites": _j.dumps([
        {"name": "a", "address": "10.0.0.1", "port": 8443, "domains": ["d.org"]},
        {"name": "b", "address": "10.0.0.2", "port": 8443, "domains": ["d.org"]}])})  # dominio ripetuto


@pytest.mark.parametrize("controllo,campo,valore", [
    (R.rete, "ip", "192.168.1.29"), (R.rete, "ip", "192.168.1.0/24"), (R.rete, "ip", "x"),
    (R.rete, "gateway", "x"), (R.rete, "gateway", "192.168.1.29"), (R.rete, "dns", ""),
    (R.sito, "sito", "famiglia"), (R.sito, "sito", "Fam.example.org"), (R.sito, "sito", "a.org;reboot"),
    (R.sito, "proxy", ""), (R.sito, "proxy", "192.168.1.29"),
    (R.accesso, "amministrazione", "0.0.0.0/0"), (R.accesso, "porta", "443"), (R.accesso, "porta", "70000"),
    (R.tang, "tang", "192.168.1.28:7500"), (R.tang, "tang", "https://192.168.1.28:7500"),
    (R.tang, "tang", "http://10.0.0.5:7500"), (R.tang, "tang", ""), (R.tang, "apertura", "chiave"), (R.tang, "tang", "http://192.168.1.28:99999"),
    (R.amministratore, "email", "x"), (R.amministratore, "password", "corta"),
    (R.amministratore, "root2", "altra-password"), (R.disco, "disco", ""),
])
def test_answers_sbagliate(controllo, campo, valore):
    assert controllo({**BUONE, campo: valore})


CERT_PEM = "-----BEGIN CERTIFICATE-----\nMIIabc\n-----END CERTIFICATE-----\n"
CERT_KEY = "-----BEGIN PRIVATE KEY-----\nMIIxyz\n-----END PRIVATE KEY-----\n"


def test_certificato():
    # Autofirmato (predefinito) sempre valido; componenti non-app ignorati.
    assert R.certificato(BUONE) == ""
    assert R.certificato({**BUONE, "tls_metodo": "autofirmato"}) == ""
    assert R.certificato(PROXY) == "" and R.certificato(BACKUP) == ""
    assert R.certificato({**BUONE, "tls_metodo": "boh"})
    # Carica: servono certificato e chiave in PEM.
    assert R.certificato({**BUONE, "tls_metodo": "carica"})
    assert R.certificato({**BUONE, "tls_metodo": "carica", "tls_cert": CERT_PEM, "tls_key": "xxx"})
    assert R.certificato({**BUONE, "tls_metodo": "carica", "tls_cert": CERT_PEM, "tls_key": CERT_KEY}) == ""
    # HTTP-01: email valida e server raggiungibile (non proxy/interna).
    assert R.certificato({**BUONE, "tls_metodo": "http01", "acme_email": "x"})
    assert R.certificato({**BUONE, "tls_metodo": "http01", "acme_email": "a@b.co"})  # esposizione=proxy
    assert R.certificato({**BUONE, "esposizione": "pubblico", "tls_metodo": "http01", "acme_email": "a@b.co"}) == ""
    assert R.certificato({**BUONE, "esposizione": "interna", "tls_metodo": "http01", "acme_email": "a@b.co"})
    # DNS-01: provider valido e credenziali presenti (va bene anche dietro proxy).
    base = {**BUONE, "tls_metodo": "dns01", "acme_email": "a@b.co"}
    assert R.certificato(base)                                   # manca provider
    assert R.certificato({**base, "dns_provider": "pippo"})      # provider sconosciuto
    assert R.certificato({**base, "dns_provider": "cloudflare"}) # mancano credenziali
    assert R.certificato({**base, "dns_provider": "cloudflare", "dns_credenziali": "dns_cloudflare_api_token = xyz"}) == ""


def test_parse_siti_domini_multipli():
    # Un sito con due domini separati da spazio: entrambi vanno catturati.
    siti = R.parse_siti("demo 10.27.22.27 8443 demo-school.eduwisp.org demo-family.eduwisp.org")
    assert siti == [{"name": "demo", "address": "10.27.22.27", "port": 8443,
                     "domains": ["demo-school.eduwisp.org", "demo-family.eduwisp.org"]}]
    # Separatore a virgola, più righe, e porta non numerica lasciata com'è.
    siti = R.parse_siti("a 10.0.0.1 8443 x.example.org,y.example.org\nb 10.0.0.2 porta z.example.org")
    assert siti[0]["domains"] == ["x.example.org", "y.example.org"]
    assert siti[1] == {"name": "b", "address": "10.0.0.2", "port": "porta", "domains": ["z.example.org"]}
    # Righe incomplete (meno di 4 campi) o vuote vengono ignorate.
    assert R.parse_siti("\nsolo tre campi\n") == []


import engine as E  # noqa: E402


def test_rete_proxy_due_schede():
    base = dict(BUONE, componenti="proxy", ip="10.27.22.30/24",
                ip_wan="194.28.98.62/29", gateway="194.28.98.57")
    assert R.rete(base) == ""                              # WAN valida, gateway nella WAN
    assert R.rete({**base, "ip_wan": "194.28.98.62"})      # WAN senza maschera
    assert R.rete({**base, "ip_wan": ""})                  # WAN mancante
    assert R.rete({**base, "gateway": "10.27.22.1"}) == ""  # gateway nella LAN: accettato, nessun vincolo di sottorete
    assert R.rete({**base, "gateway": "non-ip"})           # gateway non valido
    assert R.rete({**base, "ip_wan": "10.27.22.40/24"})    # WAN sovrapposta alla LAN
    assert R.rete(dict(BUONE, ip_wan="qualcosa")) == ""    # senza proxy, ip_wan è ignorato


def test_genera_interfaces():
    una = E.genera_interfaces("ens18", "10.0.0.5/24", "10.0.0.1")
    assert "iface ens18 inet static" in una and "address 10.0.0.5/24" in una and "gateway 10.0.0.1" in una
    due = E.genera_interfaces("ens18", "10.27.22.30/24", "194.28.98.57",
                              scheda_wan="ens19", ip_wan="194.28.98.62/29")
    lan = due.split("auto ens19")[0]
    assert "10.27.22.30/24" in lan and "gateway" not in lan          # gateway nella WAN: sta sulla WAN
    assert "iface ens19 inet static" in due and "address 194.28.98.62/29" in due and "gateway 194.28.98.57" in due
    # gateway sulla LAN (host/router locale che instrada anche il blocco pubblico): sta sulla LAN
    due2 = E.genera_interfaces("ens18", "10.27.22.30/24", "10.27.22.5",
                               scheda_wan="ens19", ip_wan="194.28.98.62/29")
    lan2, wan2 = due2.split("auto ens19")
    assert "gateway 10.27.22.5" in lan2                              # default sulla LAN
    assert "address 194.28.98.62/29" in wan2 and "gateway" not in wan2  # WAN senza gateway


def test_accessi_solo_proxy():
    righe = R.accessi({"componenti": "proxy", "ip": "10.27.22.30/24"})
    testo = "\n".join(righe)
    assert "9443" in testo          # pannello di gestione
    assert "Scuola" not in testo    # niente URL app sul proxy
    assert "Famiglia" not in testo


def test_accessi_scuola_e_famiglia():
    r = {"componenti": "school family", "ip": "10.27.22.27/24",
         "sito_scuola": "demo-school.eduwisp.org", "sito_famiglia": "demo-family.eduwisp.org",
         "utente": "preside", "password": "Segreta123!"}
    testo = "\n".join(R.accessi(r))
    assert "https://demo-school.eduwisp.org" in testo
    assert "https://demo-family.eduwisp.org" in testo
    assert "preside" in testo and "Segreta123!" in testo   # utente e password a video
    assert "9443" in testo
