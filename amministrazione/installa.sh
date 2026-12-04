#!/bin/bash
# Mette nel sistema da installare le comodità per chi lo amministra.
# Uso (dalla costruzione della ISO): installa.sh <radice del sistema> [family|backup]
set -euo pipefail
QUI=$(cd "$(dirname "$0")" && pwd)
R=$1
PRODOTTO=${2:-family}
[ -f "$QUI/logo-$PRODOTTO.txt" ] || { echo "Prodotto sconosciuto: $PRODOTTO" >&2; exit 1; }
install -d -m 0755 "$R/etc/fastfetch" "$R/etc/vim" "$R/usr/local/sbin"
install -m 0644 "$QUI/fastfetch.jsonc" "$R/etc/fastfetch/eduwisp.jsonc"
install -m 0644 "$QUI/logo-$PRODOTTO.txt" "$R/etc/fastfetch/eduwisp-logo.txt"
install -m 0644 "$QUI/vimrc.local" "$R/etc/vim/vimrc.local"
sed "s/EduWISP Family/EduWISP ${PRODOTTO^}/" "$QUI/motd" > "$R/etc/motd"
chmod 0644 "$R/etc/motd"
install -m 0755 "$QUI/up2date" "$R/usr/local/sbin/up2date"
grep -q 'EduWISP Family' "$R/etc/bash.bashrc" || cat "$QUI/bashrc" >> "$R/etc/bash.bashrc"
grep -q 'EduWISP Family' "$R/etc/screenrc" || cat "$QUI/screenrc" >> "$R/etc/screenrc"
