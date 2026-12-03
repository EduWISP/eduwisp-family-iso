# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import risposte as R  # noqa: E402

BUONE = dict(
    disco="/dev/vda", ip="192.168.1.29/24", gateway="192.168.1.1", dns="9.9.9.9 1.1.1.1",
    sito="famiglia.example.org", esposizione="proxy", proxy="192.168.1.28",
    amministrazione="192.168.1.0/24", porta="2400", chiave="github:esempio",
    email="admin@example.org", utente="admin",
    password="password-uno-1", password2="password-uno-1", root="password-due-2", root2="password-due-2",
)


def test_risposte_buone():
    assert [f(BUONE) for f in (R.disco, R.rete, R.sito, R.accesso, R.amministratore)] == [""] * 5
    assert R.rete_di("192.168.1.29/24") == "192.168.1.0/24"


@pytest.mark.parametrize("controllo,campo,valore", [
    (R.rete, "ip", "192.168.1.29"), (R.rete, "ip", "192.168.1.0/24"), (R.rete, "ip", "x"),
    (R.rete, "gateway", "10.0.0.1"), (R.rete, "gateway", "192.168.1.29"), (R.rete, "dns", ""),
    (R.sito, "sito", "famiglia"), (R.sito, "sito", "Fam.example.org"), (R.sito, "sito", "a.org;reboot"),
    (R.sito, "proxy", ""), (R.sito, "proxy", "192.168.1.29"),
    (R.accesso, "amministrazione", "0.0.0.0/0"), (R.accesso, "porta", "443"), (R.accesso, "porta", "70000"),
    (R.accesso, "chiave", "ciao"), (R.accesso, "chiave", "ssh-ed25519 AAAA\ncommand"),
    (R.amministratore, "email", "x"), (R.amministratore, "password", "corta"),
    (R.amministratore, "root2", "altra-password"), (R.disco, "disco", ""),
])
def test_risposte_sbagliate(controllo, campo, valore):
    assert controllo({**BUONE, campo: valore})
