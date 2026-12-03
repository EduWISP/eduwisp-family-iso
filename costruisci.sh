#!/bin/bash
# Costruisce la ISO EduWISP famiglia. Da root, su Debian 13.
#   sudo ./costruisci.sh <cartella del ruolo ansible-eduwisp> <commit>
# Servono: mmdebstrap squashfs-tools grub-pc-bin grub-efi-amd64-bin xorriso mtools
# I pacchetti arrivano da Debian: apt ne verifica le firme.
set -euo pipefail
QUI=$(cd "$(dirname "$0")" && pwd)
RUOLO=$1 COMMIT=${2:-HEAD}
SPECCHIO=${SPECCHIO:-http://deb.debian.org/debian}
SICUREZZA=${SICUREZZA:-http://security.debian.org/debian-security}
[ "$(id -u)" = 0 ] || { echo "Serve root." >&2; exit 1; }
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(date +%s)}
VERSIONE=$(date +%Y%m%d)-alpha
OUT="$QUI/uscita/eduwisp-famiglia-$VERSIONE-amd64.iso"
[ ! -e "$OUT" ] || { echo "Esiste già: $OUT" >&2; exit 1; }
L=$(mktemp -d "$QUI/lavoro.XXXXXX"); trap 'rm -rf "${L:?}"' EXIT
mkdir -p "$QUI/uscita" "$L/iso/live" "$L/iso/eduwisp/installa/ansible-eduwisp" "$L/iso/boot/grub"

FONTI=("deb $SPECCHIO trixie main non-free-firmware" "deb $SPECCHIO trixie-updates main non-free-firmware" "deb $SICUREZZA trixie-security main non-free-firmware")
COMUNI=linux-image-amd64,systemd-sysv,dbus,udev,kmod,iproute2,ifupdown,locales,console-setup,keyboard-configuration,cryptsetup,lvm2,ca-certificates

echo "== sistema da installare"
mmdebstrap --variant=important --components=main,non-free-firmware \
  --include="$COMUNI,cryptsetup-initramfs,systemd-cryptsetup,openssh-server,grub-pc-bin,grub-efi-amd64-bin,grub-efi-amd64-signed,shim-signed,grub2-common,ansible,git,python3-venv,curl,openssl,sudo,qemu-guest-agent,systemd-timesyncd,nano" \
  --customize-hook='echo "it_IT.UTF-8 UTF-8" > "$1/etc/locale.gen"; chroot "$1" locale-gen; echo LANG=it_IT.UTF-8 > "$1/etc/default/locale"; ln -sf /usr/share/zoneinfo/Europe/Rome "$1/etc/localtime"; echo Europe/Rome > "$1/etc/timezone"; rm -f "$1"/etc/ssh/ssh_host_*; chroot "$1" passwd -l root' \
  trixie "$L/sistema.tar" "${FONTI[@]}"
mksquashfs - "$L/iso/eduwisp/sistema.squashfs" -tar -root-mode 0755 -root-uid 0 -root-gid 0 -comp zstd -Xcompression-level 15 -quiet -no-progress < "$L/sistema.tar"
rm "$L/sistema.tar"

echo "== installatore"
mkdir "$L/installatore"
cp "$QUI"/installatore-eduwisp/{interfaccia.py,motore.py,risposte.py,eduwisp-mark.svg} "$L/installatore/"
cp "$QUI"/installatore-eduwisp/{eduwisp-installatore.service,avvia.sh} "$L/installatore/"
mmdebstrap --variant=important --components=main,non-free-firmware \
  --include="$COMUNI,live-boot,live-boot-initramfs-tools,gdisk,parted,dosfstools,e2fsprogs,squashfs-tools,xserver-xorg-core,xserver-xorg-input-libinput,xserver-xorg-video-fbdev,xserver-xorg-video-vesa,xinit,x11-xserver-utils,x11-xkb-utils,openbox,python3-gi,gir1.2-gtk-3.0,librsvg2-common,fonts-dejavu-core,adwaita-icon-theme" \
  --customize-hook="copy-in '$L/installatore' /opt" \
  --customize-hook='echo "it_IT.UTF-8 UTF-8" > "$1/etc/locale.gen"; chroot "$1" locale-gen; echo LANG=it_IT.UTF-8 > "$1/etc/default/locale"; echo eduwisp-installatore > "$1/etc/hostname"; mv "$1/opt/installatore/eduwisp-installatore.service" "$1/etc/systemd/system/"; chmod 0755 "$1"/opt/installatore/*.py "$1/opt/installatore/avvia.sh"; chroot "$1" systemctl enable eduwisp-installatore.service; chroot "$1" systemctl mask getty@tty1.service; chroot "$1" passwd -l root' \
  --customize-hook="copy-out /boot '$L'" \
  trixie "$L/live.tar" "${FONTI[@]}"
mksquashfs - "$L/iso/live/filesystem.squashfs" -tar -root-mode 0755 -root-uid 0 -root-gid 0 -comp zstd -Xcompression-level 15 -quiet -no-progress < "$L/live.tar"
rm "$L/live.tar"
cp "$L"/boot/vmlinuz-* "$L/iso/live/vmlinuz"
cp "$L"/boot/initrd.img-* "$L/iso/live/initrd.img"

echo "== ruolo e primo avvio"
git -c safe.directory='*' -C "$RUOLO" archive "$COMMIT" | tar -x -C "$L/iso/eduwisp/installa/ansible-eduwisp"
cp -r "$QUI/primo-avvio" "$L/iso/eduwisp/installa/"
{ echo "EduWISP famiglia $VERSIONE"; echo "ansible-eduwisp $(git -c safe.directory='*' -C "$RUOLO" rev-parse "$COMMIT")"; } > "$L/iso/eduwisp/installa/versione"

cat > "$L/iso/boot/grub/grub.cfg" <<'G'
insmod all_video
set timeout=5
set default=0
set menu_color_normal=light-gray/black
set menu_color_highlight=white/blue
search --no-floppy --set=root --label EDUWISP_FAMIGLIA
menuentry 'Installa EduWISP famiglia (alpha)' {
  linux /live/vmlinuz boot=live noprompt noeject eduwisp.installatore quiet
  initrd /live/initrd.img
}
menuentry 'Installa EduWISP famiglia (alpha), grafica semplice' {
  linux /live/vmlinuz boot=live noprompt noeject eduwisp.installatore nomodeset quiet
  initrd /live/initrd.img
}
G
grub-mkrescue -o "$OUT" "$L/iso" -- -volid EDUWISP_FAMIGLIA 2>&1 | tail -2
(cd "$QUI/uscita" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256")
[ -z "${SUDO_UID:-}" ] || chown -R "$SUDO_UID:$SUDO_GID" "$QUI/uscita"
echo "Creata: $OUT"
