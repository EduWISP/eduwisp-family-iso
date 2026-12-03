#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Motore dell'installatore: prepara il disco e copia il sistema.

Le risposte arrivano in JSON su stdin; su stdout esce una riga JSON per ogni passo. Parte solo
dall'immagine avviabile EduWISP: su un computer qualsiasi si rifiuta.
"""

import json
import os
import re
import secrets
import subprocess
import sys
import time

import risposte as controlli

T = "/target"
SISTEMA = "/run/live/medium/eduwisp/sistema.squashfs"
INSTALLA = "/run/live/medium/eduwisp/installa"
REGISTRO = "/var/log/eduwisp-installatore.log"
ALFABETO = "abcdefghjkmnpqrstuvwxyz23456789"  # senza caratteri che si confondono


def di(percento, testo, **altro):
    print(json.dumps({"percento": percento, "testo": testo, **altro}), flush=True)


def esegui(*comando, ingresso=None):
    with open(REGISTRO, "a") as log:
        log.write("+ " + " ".join(comando) + "\n")
        log.flush()
        return subprocess.run(comando, input=ingresso, text=True, stdout=log, stderr=log, check=True)


def leggi(*comando):
    return subprocess.run(comando, capture_output=True, text=True, check=True).stdout.strip()


def scrivi(percorso, testo, modo=0o644):
    percorso = T + percorso
    os.makedirs(os.path.dirname(percorso), exist_ok=True)
    fd = os.open(percorso, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, modo)
    with os.fdopen(fd, "w") as f:
        f.write(testo)
    os.chmod(percorso, modo)


def dentro(*comando, ingresso=None):
    return esegui("chroot", T, *comando, ingresso=ingresso)


def partizione(disco, n):
    return f"{disco}p{n}" if disco[-1].isdigit() else f"{disco}{n}"


def scheda_di_rete():
    """La scheda collegata; se sono più d'una, la prima in ordine di nome."""
    schede = sorted(n for n in os.listdir("/sys/class/net") if os.path.exists(f"/sys/class/net/{n}/device"))
    for n in schede:
        esegui("ip", "link", "set", n, "up")
    time.sleep(4)
    for n in schede:
        with open(f"/sys/class/net/{n}/operstate") as f:
            if f.read().strip() == "up":
                return n
    if not schede:
        raise RuntimeError("nessuna scheda di rete trovata")
    return schede[0]


def prepara_disco(disco, codice):
    esegui("wipefs", "-a", disco)
    esegui("sgdisk", "-Z", disco)
    esegui("sgdisk", "-n1:0:+1M", "-t1:ef02", "-n2:0:+512M", "-t2:ef00", "-n3:0:+1G", "-t3:8300", "-n4:0:0", "-t4:8309", disco)
    esegui("partprobe", disco)
    esegui("udevadm", "settle")
    efi, avvio, cifrata = (partizione(disco, n) for n in (2, 3, 4))
    for p in (efi, avvio, cifrata):
        esegui("wipefs", "-a", p)
    esegui("cryptsetup", "luksFormat", "--type", "luks2", "--batch-mode", "--key-file", "-", cifrata, ingresso=codice)
    esegui("cryptsetup", "open", "--key-file", "-", cifrata, "eduwisp_cifrato", ingresso=codice)
    esegui("pvcreate", "-ffy", "/dev/mapper/eduwisp_cifrato")
    esegui("vgcreate", "eduwisp", "/dev/mapper/eduwisp_cifrato")
    esegui("lvcreate", "-y", "-n", "swap", "-L", "2G", "eduwisp")
    esegui("lvcreate", "-y", "-n", "root", "-l", "100%FREE", "eduwisp")
    esegui("mkfs.vfat", "-F32", "-n", "EFI", efi)
    esegui("mkfs.ext4", "-q", "-F", "-L", "avvio", avvio)
    esegui("mkfs.ext4", "-q", "-F", "-L", "sistema", "/dev/eduwisp/root")
    esegui("mkswap", "/dev/eduwisp/swap")
    os.makedirs(T, exist_ok=True)
    esegui("mount", "/dev/eduwisp/root", T)
    for p, dove in ((avvio, "/boot"), (efi, "/boot/efi")):
        os.makedirs(T + dove, exist_ok=True)
        esegui("mount", p, T + dove)
    return efi, avvio, cifrata


def copia_sistema():
    p = subprocess.Popen(["unsquashfs", "-f", "-percentage", "-d", T, SISTEMA], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    fatto = -1
    for riga in p.stdout:
        m = re.search(r"(\d+)\s*$", riga)
        if m and int(m[1]) <= 100 and int(m[1]) // 10 != fatto:
            fatto = int(m[1]) // 10
            di(20 + fatto * 4, "Copia del sistema")
    if p.wait():
        raise RuntimeError("copia del sistema non riuscita")
    # La cartella principale non deve mai essere scrivibile da tutti.
    os.chown(T, 0, 0)
    os.chmod(T, 0o755)


def configura(r, disco, efi, avvio, cifrata):
    uuid = {k: leggi("blkid", "-s", "UUID", "-o", "value", p) for k, p in (("efi", efi), ("avvio", avvio), ("cifrata", cifrata))}
    scrivi("/etc/crypttab", f"eduwisp_cifrato UUID={uuid['cifrata']} none luks,discard\n", 0o600)
    scrivi("/etc/fstab", "/dev/eduwisp/root / ext4 errors=remount-ro 0 1\n"
           f"UUID={uuid['avvio']} /boot ext4 defaults 0 2\nUUID={uuid['efi']} /boot/efi vfat umask=0077 0 1\n/dev/eduwisp/swap none swap sw 0 0\n")
    nome = r["sito"].split(".")[0]
    scrivi("/etc/hostname", r["sito"] + "\n")
    scrivi("/etc/hosts", f"127.0.0.1 localhost\n{r['ip'].split('/')[0]} {r['sito']} {nome}\n::1 localhost ip6-localhost ip6-loopback\n")
    scrivi("/etc/network/interfaces", "auto lo\niface lo inet loopback\n\n"
           f"auto {scheda_di_rete()}\niface {scheda_di_rete()} inet static\n    address {r['ip']}\n    gateway {r['gateway']}\n")
    scrivi("/etc/resolv.conf", "".join(f"nameserver {d}\n" for d in r["dns"].split()))
    scrivi("/etc/default/keyboard", 'XKBMODEL="pc105"\nXKBLAYOUT="it"\n')
    scrivi("/etc/machine-id", "")


def avvio_del_sistema(disco):
    for d in ("dev", "proc", "sys", "run"):
        esegui("mount", "--rbind", "/" + d, f"{T}/{d}")
        esegui("mount", "--make-rslave", f"{T}/{d}")
    dentro("ssh-keygen", "-A")
    # Il sistema ha già driver video e tema nell'initramfs (costruisci.sh): senza, in UEFI la richiesta
    # del codice del disco è illeggibile.
    # Lo sfondo del menu sta in /boot, l'unica parte leggibile prima del codice.
    os.makedirs(T + "/boot/grub", exist_ok=True)
    esegui("cp", "-r", T + "/usr/share/eduwisp/grub", T + "/boot/grub/eduwisp")
    scrivi("/etc/default/grub", 'GRUB_DEFAULT=0\nGRUB_TIMEOUT=3\nGRUB_DISTRIBUTOR="EduWISP famiglia"\n'
           'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\nGRUB_CMDLINE_LINUX=""\nGRUB_DISABLE_OS_PROBER=true\n'
           "GRUB_GFXMODE=1024x768,auto\nGRUB_THEME=/boot/grub/eduwisp/theme.txt\n")
    dentro("update-initramfs", "-u", "-k", "all")
    dentro("grub-install", "--target=i386-pc", "--recheck", disco)
    # Percorso standard di UEFI, firmato per Secure Boot: funziona senza voci nella memoria della scheda.
    dentro("grub-install", "--target=x86_64-efi", "--efi-directory=/boot/efi", "--removable", "--uefi-secure-boot", "--no-nvram",
           "--bootloader-id=debian")  # il GRUB firmato cerca la configurazione in EFI/debian
    dentro("update-grub")


def lascia_le_risposte(r, codice):
    """Servono al primo avvio, che poi le distrugge. Stanno solo sul disco cifrato."""
    esegui("cp", "-r", INSTALLA, T + "/opt/eduwisp-installa")
    esegui("cp", T + "/opt/eduwisp-installa/primo-avvio/eduwisp-primo-avvio.service", T + "/etc/systemd/system/")
    esegui("chmod", "0755", T + "/opt/eduwisp-installa/primo-avvio/configura.sh")
    dentro("systemctl", "enable", "eduwisp-primo-avvio.service")
    base = "/var/lib/eduwisp-installa/risposte"
    os.makedirs(T + base, mode=0o700, exist_ok=True)
    os.chmod(T + base, 0o700)
    for k in ("sito", "esposizione", "proxy", "amministrazione", "porta", "email", "utente", "password"):
        scrivi(f"{base}/{k}", r[k], 0o600)
    scrivi("/root/EDUWISP-CODICI.txt", "EduWISP - codici di questo server\n\n"
           f"Disco cifrato (serve a ogni avvio): {codice}\n\n"
           "Copia questo codice FUORI dal server, poi puoi cancellare il file:\n  shred -u /root/EDUWISP-CODICI.txt\n", 0o600)


def chiudi_disco():
    """Tutto scritto e smontato prima del riavvio."""
    for d in ("run", "sys", "proc", "dev"):
        esegui("umount", "-R", "-l", f"{T}/{d}")
    esegui("umount", "-R", T)
    esegui("sync")
    # Se un servizio tiene ancora il volume lo chiude il riavvio: i dati sono già scritti.
    for comando in (("vgchange", "-an", "eduwisp"), ("cryptsetup", "close", "eduwisp_cifrato")):
        try:
            esegui(*comando)
        except subprocess.CalledProcessError:
            break


def installa():
    with open("/proc/cmdline") as f:
        if os.geteuid() or "eduwisp.installatore" not in f.read().split() or not os.path.exists(SISTEMA):
            di(0, "Si può usare solo dall'immagine avviabile EduWISP.")
            return 1
    os.umask(0o022)
    r = json.load(sys.stdin)
    for controllo in (controlli.disco, controlli.rete, controlli.sito, controlli.accesso, controlli.amministratore):
        errore = controllo(r)
        if errore:
            di(0, errore)
            return 1
    codice = "-".join("".join(secrets.choice(ALFABETO) for _ in range(5)) for _ in range(5))
    disco = r["disco"]
    try:
        di(5, "Cifratura del disco")
        parti = prepara_disco(disco, codice)
        di(20, "Copia del sistema")
        copia_sistema()
        di(65, "Rete e nome del server")
        configura(r, disco, *parti)
        di(75, "Avvio del sistema")
        avvio_del_sistema(disco)
        dentro("chpasswd", ingresso=f"root:{r['root']}\n")
        di(92, "Ultimi passi")
        lascia_le_risposte(r, codice)
        esegui("sync")
        chiudi_disco()
    except (subprocess.CalledProcessError, OSError, RuntimeError) as e:
        passo = " ".join(e.cmd[:3]) if isinstance(e, subprocess.CalledProcessError) else str(e)
        di(0, f"errore in: {passo}")
        return 1
    di(100, "Installazione completata", codice=codice)
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["installa"]:
        sys.exit(installa())
    if sys.argv[1:] == ["riavvia"]:
        with open("/proc/cmdline") as f:
            if "eduwisp.installatore" in f.read().split():
                # Un solo --force: non aspetta i servizi, ma smonta tutto prima di riavviare.
                subprocess.run(["systemctl", "reboot", "--force"], check=False)
