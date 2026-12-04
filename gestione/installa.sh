#!/bin/bash
# Mette il pannello web di gestione (ADR-0033) nel sistema da installare. Si accende al primo avvio.
# Uso (dalla costruzione della ISO): installa.sh <radice del sistema>
set -euo pipefail
QUI=$(cd "$(dirname "$0")" && pwd)
R=$1
chroot "$R" getent passwd eduwisp-gestione >/dev/null || \
  chroot "$R" useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin eduwisp-gestione
install -d -m 0755 "$R/usr/lib/eduwisp-gestione"
install -m 0755 "$QUI/eduwisp_gestione.py" "$R/usr/lib/eduwisp-gestione/eduwisp_gestione.py"
install -m 0644 "$QUI/stile.css" "$QUI/logo.svg" "$R/usr/lib/eduwisp-gestione/"
ln -sf /usr/lib/eduwisp-gestione/eduwisp_gestione.py "$R/usr/local/sbin/eduwisp-gestione"
install -m 0644 "$QUI/eduwisp-gestione.service" "$R/etc/systemd/system/eduwisp-gestione.service"
install -d -m 0700 "$R/etc/eduwisp-gestione"
chroot "$R" chown eduwisp-gestione:eduwisp-gestione /etc/eduwisp-gestione
