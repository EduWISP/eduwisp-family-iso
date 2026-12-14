# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regressione: su una VM all-in-one (scuola + famiglia) i singleton di host
(CrowdSec, backup locale) li configura la scuola, una volta sola. La famiglia
deve saltarli, altrimenti riconfigura la stessa istanza CrowdSec a livello di
host (svuotando le credenziali LAPI) e reinizializza il repo borg condiviso,
facendo fallire il first-boot. Bug trovato al primo reset reale da ISO."""
import pathlib

import yaml

RADICE = pathlib.Path(__file__).resolve().parents[2]
INSTALL = RADICE / "first-boot" / "install.yml"


def _play(nome):
    plays = []
    for doc in yaml.safe_load_all(INSTALL.read_text()):
        if isinstance(doc, list):
            plays.extend(doc)
        elif isinstance(doc, dict):
            plays.append(doc)
    for play in plays:
        if isinstance(play, dict) and play.get("name") == nome:
            return play
    raise AssertionError(f"play non trovato: {nome}")


def test_scuola_e_proprietaria_dei_singleton_di_host():
    scuola = _play("Scuola (server applicativo)")["vars"]
    # La scuola, quando c'è, possiede CrowdSec (LAPI locale) e il backup locale.
    assert scuola["eduwisp_crowdsec_enabled"] is True
    assert scuola["eduwisp_crowdsec_is_lapi"] is True
    # backup_enabled non sovrascritto nel play scuola => default True (lei crea il repo).
    assert "eduwisp_backup_enabled" not in scuola


def test_famiglia_salta_i_singleton_quando_la_scuola_e_co_installata():
    fam = _play("Famiglia (server applicativo)")["vars"]
    # Gatati su "scuola assente": co-installata la scuola => famiglia non li tocca.
    for chiave in ("eduwisp_crowdsec_enabled", "eduwisp_backup_enabled"):
        espr = str(fam[chiave])
        assert "'school' not in componenti" in espr, (chiave, espr)
    # La famiglia, quando è da sola, ha comunque la LAPI locale: is_lapi sempre vero,
    # mai gatato (un agente senza url/password andrebbe in crash-loop).
    assert fam["eduwisp_crowdsec_is_lapi"] is True
    assert "componenti" not in str(fam["eduwisp_crowdsec_is_lapi"])
