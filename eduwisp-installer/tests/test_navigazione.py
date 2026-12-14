# SPDX-License-Identifier: AGPL-3.0-or-later
"""La navigazione tra i passi non deve usare indici assoluti scritti a mano:
cambiare l'ordine o aggiungere un passo li rende sbagliati in silenzio (es.
finito() che tornava a self.vai(8) = Installazione invece di Codice dei dati).
I salti devono essere relativi (self.passo +/- 1) o simbolici (self.p("..."))."""
import os
import re

INTERFACE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "interface.py"))


def test_nessun_indice_di_passo_scritto_a_mano():
    with open(INTERFACE) as f:
        src = f.read()
    # self.vai(<cifra>...) con un numero letterale come argomento è vietato.
    colpevoli = re.findall(r"self\.vai\(\s*\d", src)
    assert not colpevoli, (
        f"self.vai() con indice numerico assoluto: {colpevoli}. "
        "Usa self.passo +/- 1 oppure self.p(\"<nome passo>\")."
    )
