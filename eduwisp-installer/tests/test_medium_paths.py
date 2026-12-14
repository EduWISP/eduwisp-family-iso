# SPDX-License-Identifier: AGPL-3.0-or-later
"""I percorsi che l'engine legge dal medium live devono combaciare con le cartelle
che build.sh crea e popola. Un disallineamento (es. install/installa) fa fallire
l'installazione solo al primo uso reale della ISO: questo test lo blocca prima."""
import os
import re

QUI = os.path.dirname(__file__)
ENGINE = os.path.abspath(os.path.join(QUI, "..", "engine.py"))
BUILD = os.path.abspath(os.path.join(QUI, "..", "..", "build.sh"))


def _engine_src():
    with open(ENGINE) as f:
        return f.read()


def _build_src():
    with open(BUILD) as f:
        return f.read()


def _medium_name(costante, src):
    # es. SISTEMA = "/run/live/medium/eduwisp/sistema.squashfs" -> "sistema.squashfs"
    m = re.search(rf'{costante}\s*=\s*"/run/live/medium/eduwisp/([^"]+)"', src)
    assert m, f"costante {costante} non trovata in engine.py"
    return m.group(1)


def test_cartella_install_esiste_nel_build():
    """Ciò che l'engine copia dal medium (INSTALLA) deve essere una cartella che
    build.sh crea sotto iso/eduwisp/."""
    nome = _medium_name("INSTALLA", _engine_src())  # prima riga del path (cartella)
    cartella = nome.split("/")[0]
    build = _build_src()
    assert f"iso/eduwisp/{cartella}/" in build or f"iso/eduwisp/{cartella} " in build, (
        f"engine.py legge /run/live/medium/eduwisp/{cartella} ma build.sh non crea "
        f"iso/eduwisp/{cartella} (disallineamento install/installa?)"
    )


def test_squashfs_del_sistema_combacia():
    nome = _medium_name("SISTEMA", _engine_src())
    assert f"iso/eduwisp/{nome}" in _build_src(), (
        f"engine.py legge {nome} ma build.sh non lo produce"
    )
