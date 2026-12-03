# SPDX-License-Identifier: AGPL-3.0-or-later
import importlib.machinery
import importlib.util
import os

P = os.path.join(os.path.dirname(__file__), "..", "..", "primo-avvio", "eduwisp-start-config")
carica = importlib.machinery.SourceFileLoader("start_config", os.path.abspath(P))
S = importlib.util.module_from_spec(importlib.util.spec_from_loader("start_config", carica))
carica.exec_module(S)

CHIAVE = "ssh-ed25519 " + "A" * 68
ALTRA = "ssh-ed25519 " + "B" * 68


def test_solo_chiavi_pubbliche_senza_opzioni():
    assert S.chiavi_da(f"{CHIAVE} io@pc\n\nciao\n{ALTRA}") == [CHIAVE, ALTRA]
    assert S.corpo('command="sh" ' + CHIAVE) is None
    assert S.corpo("-----BEGIN OPENSSH PRIVATE KEY-----") is None


def test_la_prova_vale_solo_con_una_chiave_autorizzata():
    assert S.entrata_con(f"publickey {CHIAVE}\n", [CHIAVE]) == CHIAVE
    assert S.entrata_con(f"publickey {ALTRA}\n", [CHIAVE]) is None
    assert S.entrata_con("password\n", [CHIAVE]) is None
    assert S.entrata_con("", [CHIAVE]) is None


def test_password():
    assert S.password_debole("corta", "corta", False)
    assert S.password_debole("abbastanza-lunga", "diversa-lunga-1", False)
    assert S.password_debole("abbastanza-lunga", "abbastanza-lunga", True)
    assert S.password_debole("abbastanza-lunga", "abbastanza-lunga", False) == ""


def _scadenza(monkeypatch, tmp_path, valore, aperto=True):
    chiuso = []
    monkeypatch.setattr(S, "APERTO", str(tmp_path / "aperto"))
    monkeypatch.setattr(S, "SCADENZA", str(tmp_path / "scadenza"))
    monkeypatch.setattr(S, "chiudi", lambda m, aspetta: chiuso.append(aspetta))
    if aperto:
        (tmp_path / "aperto").write_text("")
    if valore is not None:
        (tmp_path / "scadenza").write_text(valore)
    S.scadenza()
    assert chiuso in ([], [False])  # mai aspettare ssh da qui: si bloccherebbero a vicenda
    return bool(chiuso)


def test_scadenza(monkeypatch, tmp_path):
    assert _scadenza(monkeypatch, tmp_path, "0")
    assert not _scadenza(monkeypatch, tmp_path, "99999999999")
    assert _scadenza(monkeypatch, tmp_path, "rotto")  # illeggibile: si chiude


def test_scadenza_mancante_e_gia_chiuso(monkeypatch, tmp_path):
    assert _scadenza(monkeypatch, tmp_path, None)
    (tmp_path / "aperto").unlink()
    assert not _scadenza(monkeypatch, tmp_path, "0", aperto=False)


def test_attesa_rimasta_da_una_sessione_caduta(monkeypatch, tmp_path):
    monkeypatch.setattr(S, "IN_ATTESA", str(tmp_path / "attesa"))
    assert not S.qualcuno_aspetta()
    (tmp_path / "attesa").write_text(str(os.getpid()))  # processo vivo, ma non è lo script
    assert not S.qualcuno_aspetta()
