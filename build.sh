#!/bin/bash
# Costruisce la ISO EduWISP Family. Da root, su Debian 13.
#   sudo ./build.sh <cartella del ruolo ansible-eduwisp> <commit>
# Servono: mmdebstrap squashfs-tools grub-pc-bin grub-common xorriso mtools dosfstools
# I pacchetti arrivano da Debian: apt ne verifica le firme.
set -euo pipefail
QUI=$(cd "$(dirname "$0")" && pwd)
ROLE=$1 COMMIT=${2:-HEAD}
# Ruoli dei componenti Proxy e Backup (ISO unica): percorso e commit dall'ambiente.
PROXY_ROLE=${PROXY_ROLE:-} PROXY_COMMIT=${PROXY_COMMIT:-HEAD}
BACKUP_ROLE=${BACKUP_ROLE:-} BACKUP_COMMIT=${BACKUP_COMMIT:-HEAD}
SPECCHIO=${SPECCHIO:-http://deb.debian.org/debian}
SICUREZZA=${SICUREZZA:-http://security.debian.org/debian-security}
[ "$(id -u)" = 0 ] || { echo "Serve root." >&2; exit 1; }
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(date +%s)}
# Versione: dal tag del rilascio (VERSION), altrimenti la data per le prove.
VERSIONE=${VERSION:-$(date +%Y%m%d)}
# Nome file fisso: il link «latest» del sito resta valido a ogni rilascio.
# La versione è nel tag, nella release e dentro la ISO (etichetta GRUB).
OUT="$QUI/output/eduwisp-amd64.iso"
[ ! -e "$OUT" ] || { echo "Esiste già: $OUT" >&2; exit 1; }
L=$(mktemp -d "$QUI/lavoro.XXXXXX"); trap 'rm -rf "${L:?}"' EXIT
mkdir -p "$QUI/output" "$L/iso/live" "$L/iso/eduwisp/install/ansible-eduwisp" \
  "$L/iso/eduwisp/install/ansible-eduwisp-proxy" "$L/iso/eduwisp/install/ansible-eduwisp-backup" "$L/iso/boot/grub"

FONTI=("deb $SPECCHIO trixie main non-free-firmware" "deb $SPECCHIO trixie-updates main non-free-firmware" "deb $SICUREZZA trixie-security main non-free-firmware")
COMUNI=linux-image-amd64,systemd-sysv,dbus,udev,kmod,iproute2,ifupdown,locales,console-setup,keyboard-configuration,cryptsetup,lvm2,ca-certificates

# Per chi amministra: niente compilatori né strumenti che servono solo a chi sviluppa.
AMMINISTRAZIONE=bash-completion,fastfetch,htop,screen,vim,less,wget,whois,iputils-ping,bind9-dnsutils,traceroute,tree,ncdu,qrencode

echo "== sistema da installare"
mmdebstrap --variant=important --components=main,non-free-firmware \
  --include="$COMUNI,systemd-cryptsetup,openssh-server,grub-pc-bin,grub-efi-amd64-bin,grub-efi-amd64-signed,shim-signed,grub2-common,ansible,git,python3-venv,curl,openssl,sudo,qemu-guest-agent,systemd-timesyncd,nano,plymouth,plymouth-label,clevis,clevis-luks,clevis-tpm2,tpm2-tools,fontconfig-config,fonts-dejavu-core,zstd,certbot,python3-certbot-dns-rfc2136,python3-certbot-dns-cloudflare,python3-certbot-dns-route53,python3-certbot-dns-google,python3-certbot-dns-desec,python3-certbot-dns-infomaniak,$AMMINISTRAZIONE" \
  --customize-hook="'$QUI/administration/install.sh' \"\$1\"" \
  --customize-hook="'$QUI/management/install.sh' \"\$1\"" \
  --customize-hook='mkdir -p "$1/usr/share/plymouth/themes/eduwisp" "$1/usr/share/eduwisp"' \
  --customize-hook="sync-in '$QUI/branding/plymouth' /usr/share/plymouth/themes/eduwisp" \
  --customize-hook="copy-in '$QUI/branding/grub' /usr/share/eduwisp" \
  --customize-hook='chown -R 0:0 "$1/usr/share/plymouth/themes/eduwisp" "$1/usr/share/eduwisp"; chmod -R u=rwX,go=rX "$1/usr/share/plymouth/themes/eduwisp" "$1/usr/share/eduwisp"' \
  --customize-hook='echo FRAMEBUFFER=y > "$1/etc/initramfs-tools/conf.d/eduwisp"; chroot "$1" plymouth-set-default-theme eduwisp; chroot "$1" update-initramfs -u -k all; chroot "$1" sh -c "lsinitramfs /boot/initrd.img-*" > "$1/tmp/elenco"; grep -q eduwisp.script "$1/tmp/elenco"; grep -q bochs.ko "$1/tmp/elenco"; rm "$1/tmp/elenco"' \
  --customize-hook='echo "it_IT.UTF-8 UTF-8" > "$1/etc/locale.gen"; chroot "$1" locale-gen; echo LANG=it_IT.UTF-8 > "$1/etc/default/locale"; ln -sf /usr/share/zoneinfo/Europe/Rome "$1/etc/localtime"; echo Europe/Rome > "$1/etc/timezone"; rm -f "$1"/etc/ssh/ssh_host_*; chroot "$1" passwd -l root' \
  --customize-hook="copy-out /usr/lib/shim /usr/lib/grub/x86_64-efi-signed '$L'" \
  trixie "$L/sistema.tar" "${FONTI[@]}"
mksquashfs - "$L/iso/eduwisp/sistema.squashfs" -tar -root-mode 0755 -root-uid 0 -root-gid 0 -comp zstd -Xcompression-level 15 -quiet -no-progress < "$L/sistema.tar"
rm "$L/sistema.tar"

echo "== installer"
mkdir "$L/installer"
cp "$QUI"/eduwisp-installer/{interface.py,engine.py,answers.py,eduwisp-mark.svg} "$L/installer/"
cp "$QUI"/eduwisp-installer/{eduwisp-installer.service,start.sh} "$L/installer/"
mmdebstrap --variant=important --components=main,non-free-firmware \
  --include="$COMUNI,clevis,clevis-luks,clevis-tpm2,tpm2-tools,live-boot,live-boot-initramfs-tools,gdisk,parted,dosfstools,e2fsprogs,squashfs-tools,xserver-xorg-core,xserver-xorg-input-libinput,xserver-xorg-video-fbdev,xserver-xorg-video-vesa,xinit,x11-xserver-utils,x11-xkb-utils,openbox,python3-gi,gir1.2-gtk-3.0,librsvg2-common,fonts-dejavu-core,adwaita-icon-theme" \
  --customize-hook="copy-in '$L/installer' /opt" \
  --customize-hook='chown -R 0:0 "$1/opt/installer"' \
  --customize-hook='echo "it_IT.UTF-8 UTF-8" > "$1/etc/locale.gen"; chroot "$1" locale-gen; echo LANG=it_IT.UTF-8 > "$1/etc/default/locale"; echo eduwisp-installer > "$1/etc/hostname"; mv "$1/opt/installer/eduwisp-installer.service" "$1/etc/systemd/system/"; chmod 0755 "$1"/opt/installer/*.py "$1/opt/installer/start.sh"; chroot "$1" systemctl enable eduwisp-installer.service; chroot "$1" systemctl mask getty@tty1.service; chroot "$1" passwd -l root' \
  --customize-hook="copy-out /boot '$L'" \
  trixie "$L/live.tar" "${FONTI[@]}"
mksquashfs - "$L/iso/live/filesystem.squashfs" -tar -root-mode 0755 -root-uid 0 -root-gid 0 -comp zstd -Xcompression-level 15 -quiet -no-progress < "$L/live.tar"
rm "$L/live.tar"
cp "$L"/boot/vmlinuz-* "$L/iso/live/vmlinuz"
cp "$L"/boot/initrd.img-* "$L/iso/live/initrd.img"

echo "== ruoli e primo avvio"
git -c safe.directory='*' -C "$ROLE" archive "$COMMIT" | tar -x -C "$L/iso/eduwisp/install/ansible-eduwisp"
cp -r "$QUI/first-boot" "$L/iso/eduwisp/install/"
{
  echo "EduWISP $VERSIONE"
  echo "ansible-eduwisp $(git -c safe.directory='*' -C "$ROLE" rev-parse "$COMMIT")"
} > "$L/iso/eduwisp/install/version"
# Ruoli dei componenti Proxy e Backup: senza di essi l'installatore non può offrirli.
for comp in "proxy $PROXY_ROLE $PROXY_COMMIT" "backup $BACKUP_ROLE $BACKUP_COMMIT"; do
  set -- $comp
  nome=ansible-eduwisp-$1 dir=$2 commit=$3
  [ -n "$dir" ] || { echo "Manca il ruolo $nome (variabile vuota)." >&2; exit 1; }
  git -c safe.directory='*' -C "$dir" archive "$commit" | tar -x -C "$L/iso/eduwisp/install/$nome"
  echo "$nome $(git -c safe.directory='*' -C "$dir" rev-parse "$commit")" >> "$L/iso/eduwisp/install/version"
done

cp -r "$QUI/branding/grub" "$L/iso/boot/grub/eduwisp"
cat > "$L/iso/boot/grub/grub.cfg" <<'G'
search --no-floppy --set=root --label EDUWISP
if [ "$grub_platform" = pc ]; then insmod all_video; insmod gfxterm; insmod png; insmod gfxmenu; fi
# Con Secure Boot vale solo il carattere dentro il GRUB firmato.
if loadfont unicode || loadfont /boot/grub/fonts/unicode.pf2; then
  set gfxmode=1024x768,auto
  terminal_output gfxterm
  set theme=/boot/grub/eduwisp/theme.txt
fi
set timeout=10
set default=0
set color_normal=light-gray/black
set color_highlight=white/blue
set menu_color_normal=white/black
set menu_color_highlight=white/blue
menuentry 'Installa EduWISP (beta)' {
  linux /live/vmlinuz boot=live noprompt noeject eduwisp.installer quiet
  initrd /live/initrd.img
}
menuentry 'Installa EduWISP (beta), grafica semplice' {
  linux /live/vmlinuz boot=live noprompt noeject eduwisp.installer nomodeset quiet
  initrd /live/initrd.img
}
G
# UEFI con Secure Boot: shim e GRUB firmati, presi dai pacchetti Debian appena verificati; anche il
# kernel è quello firmato. Il GRUB per CD cerca /.disk/info e poi legge /boot/grub/grub.cfg.
mkdir -p "$L/iso/.disk"
cp "$L/iso/eduwisp/install/version" "$L/iso/.disk/info"
dd if=/dev/zero of="$L/esp.img" bs=1M count=12 status=none
mkfs.vfat -n EFI "$L/esp.img" > /dev/null
mmd -i "$L/esp.img" ::/EFI ::/EFI/BOOT
mcopy -i "$L/esp.img" "$L/shim/shimx64.efi.signed" ::/EFI/BOOT/BOOTX64.EFI
mcopy -i "$L/esp.img" "$L/shim/mmx64.efi.signed" ::/EFI/BOOT/mmx64.efi
mcopy -i "$L/esp.img" "$L/x86_64-efi-signed/gcdx64.efi.signed" ::/EFI/BOOT/grubx64.efi

# BIOS con GRUB, UEFI con la partizione firmata qui sopra; la ISO si può scrivere anche su USB.
grub-mkrescue -d /usr/lib/grub/i386-pc -o "$OUT" "$L/iso" -V EDUWISP \
  -append_partition 2 0xef "$L/esp.img" -appended_part_as_gpt \
  -eltorito-alt-boot -e --interval:appended_partition_2:all:: -no-emul-boot 2>&1 | tail -3
(cd "$QUI/output" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256")
[ -z "${SUDO_UID:-}" ] || chown -R "$SUDO_UID:$SUDO_GID" "$QUI/output"
echo "Creata: $OUT"
