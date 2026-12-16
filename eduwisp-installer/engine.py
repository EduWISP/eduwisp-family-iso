#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Motore dell'installatore: prepara il disco e copia il sistema.

Sistema in chiaro, che si avvia sempre da solo; dati in una partizione cifrata, aperta all'avvio
dal TPM, dal servizio Tang oppure con il codice (eduwisp-data). Le risposte arrivano in JSON
su stdin; su stdout esce una riga JSON per passo. Fuori dall'immagine EduWISP si rifiuta di partire.
"""

import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import time

import answers as checks

T = "/target"
SISTEMA = "/run/live/medium/eduwisp/sistema.squashfs"
INSTALLA = "/run/live/medium/eduwisp/install"
REGISTRO = "/var/log/eduwisp-installer.log"
ALFABETO = "abcdefghjkmnpqrstuvwxyz23456789"  # senza caratteri che si confondono
DATI = "/srv/dati"
ISTANZE = ("school", "family")  # server applicativi, nomi delle istanze (ADR-0036)


def _unici(seq):
    return list(dict.fromkeys(seq))


def cartelle(comp):
    """Cartelle che vanno sulla partizione cifrata: tutto ciò che contiene dati, per i componenti scelti.
    Montate sopra il sistema, così a dati chiusi il server parte ma i servizi restano fermi."""
    c = ["var/lib/eduwisp-install", "etc/ssl/eduwisp", "var/log/journal"]
    if "school" in comp or "family" in comp:
        c += ["var/lib/postgresql", "var/lib/valkey", "var/log/valkey", "var/log/postgresql",
              "var/cache/nginx", "var/log/nginx", "var/log/suricata", "etc/letsencrypt"]
        for i in ISTANZE:
            if i in comp:
                c += [f"opt/{i}", f"etc/{i}", f"var/lib/{i}", f"var/backups/{i}"]
    if "proxy" in comp:
        c += ["var/log/nginx", "etc/crowdsec", "var/lib/crowdsec"]
    if "backup" in comp:
        c += ["srv/borg"]  # archivi Borg (cifrati) sul disco principale: niente disco dedicato
    return _unici(c)


def unita(comp):
    """Unità che non devono partire finché i dati non sono aperti (ConditionPathIsMountPoint=/srv/dati)."""
    s = ["eduwisp-first-boot"]
    if "school" in comp or "family" in comp:
        s += ["postgresql", "postgresql@", "valkey-server", "nginx", "suricata"]
        for i in ISTANZE:
            if i in comp:
                s += [i, f"{i}-worker", f"{i}-beat", f"{i}-backup", f"{i}-backup-verify"]
    if "proxy" in comp:
        s += ["nginx", "crowdsec"]
    if "backup" in comp:
        s += ["eduwisp-borg-compact"]
    return _unici(s)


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


def schede_di_rete():
    """Tutte le schede fisiche, in ordine di nome (la prima è la LAN, la seconda la WAN sul proxy)."""
    return sorted(n for n in os.listdir("/sys/class/net") if os.path.exists(f"/sys/class/net/{n}/device"))


def genera_interfaces(scheda, ip, gateway, scheda_wan=None, ip_wan=None):
    """Contenuto di /etc/network/interfaces. Con una sola scheda: indirizzo e gateway di default.
    Con due (proxy): LAN e WAN (indirizzo pubblico). Il gateway di default si dichiara
    sull'interfaccia dalla cui sottorete è raggiungibile — di norma la LAN (quando è l'host/router
    locale a instradare anche il blocco pubblico), oppure la WAN (quando il gateway è l'ISP)."""
    out = "auto lo\niface lo inet loopback\n\n"
    if scheda_wan and ip_wan:
        gw_su_wan = False
        try:
            gw_su_wan = ipaddress.ip_address(gateway) in ipaddress.IPv4Interface(ip_wan).network
        except ValueError:
            pass
        lan = f"auto {scheda}\niface {scheda} inet static\n    address {ip}\n"
        wan = f"auto {scheda_wan}\niface {scheda_wan} inet static\n    address {ip_wan}\n"
        if gw_su_wan:
            wan += f"    gateway {gateway}\n"
        else:
            lan += f"    gateway {gateway}\n"
        out += lan + "\n" + wan
    else:
        out += f"auto {scheda}\niface {scheda} inet static\n    address {ip}\n    gateway {gateway}\n"
    return out


def prepara_disco(disco, codice):
    esegui("wipefs", "-a", disco)
    esegui("sgdisk", "-Z", disco)
    esegui("sgdisk", "-n1:0:+1M", "-t1:ef02", "-n2:0:+512M", "-t2:ef00", "-n3:0:+14G", "-t3:8300",
           "-n4:0:+2G", "-t4:8200", "-n5:0:0", "-t5:8309", disco)
    esegui("partprobe", disco)
    esegui("udevadm", "settle")
    p = {k: partizione(disco, n) for k, n in (("efi", 2), ("sistema", 3), ("swap", 4), ("dati", 5))}
    for x in p.values():
        esegui("wipefs", "-a", x)
    esegui("cryptsetup", "luksFormat", "--type", "luks2", "--batch-mode", "--key-file", "-", p["dati"], ingresso=codice)
    esegui("cryptsetup", "open", "--key-file", "-", p["dati"], "eduwisp_dati", ingresso=codice)
    esegui("mkfs.vfat", "-F32", "-n", "EFI", p["efi"])
    esegui("mkfs.ext4", "-q", "-F", "-L", "sistema", p["sistema"])
    esegui("mkfs.ext4", "-q", "-F", "-L", "dati", "/dev/mapper/eduwisp_dati")
    os.makedirs(T, exist_ok=True)
    esegui("mount", p["sistema"], T)
    os.makedirs(T + "/boot/efi", exist_ok=True)
    esegui("mount", p["efi"], T + "/boot/efi")
    return p


def copia_sistema():
    proc = subprocess.Popen(["unsquashfs", "-f", "-percentage", "-d", T, SISTEMA], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    fatto = -1
    for riga in proc.stdout:
        m = re.search(r"(\d+)\s*$", riga)
        if m and int(m[1]) <= 100 and int(m[1]) // 10 != fatto:
            fatto = int(m[1]) // 10
            di(20 + fatto * 4, "Copia del sistema")
    if proc.wait():
        raise RuntimeError("copia del sistema non riuscita")
    # La cartella principale non deve mai essere scrivibile da tutti.
    os.chown(T, 0, 0)
    os.chmod(T, 0o755)


def monta_dati(cart):
    """Le cartelle riservate passano sulla partizione cifrata, con il contenuto che il sistema aveva già."""
    os.makedirs(T + DATI, mode=0o711, exist_ok=True)
    esegui("mount", "-o", "nodev,nosuid", "/dev/mapper/eduwisp_dati", T + DATI)
    os.chmod(T + DATI, 0o711)
    # A dati chiusi fail2ban cerca comunque il registro di nginx: il file vuoto sta sotto, sul sistema.
    os.makedirs(T + "/var/log/nginx", exist_ok=True)
    open(T + "/var/log/nginx/access.log", "a").close()
    for c in cart:
        sotto, sopra = f"{T}/{c}", f"{T}{DATI}/{c}"
        os.makedirs(sotto, exist_ok=True)
        if not os.path.exists(sopra):
            os.makedirs(sopra)
            esegui("cp", "-a", sotto + "/.", sopra + "/")
            esegui("chown", "--reference", sotto, sopra)
            esegui("chmod", "--reference", sotto, sopra)
        esegui("mount", "--bind", sopra, sotto)
    os.chmod(T + "/var/lib/eduwisp-install", 0o700)
    os.chmod(T + "/etc/ssl/eduwisp", 0o700)


def configura(r, p, cart):
    r["scheda"] = scheda_di_rete()
    if r.get("ip_wan"):
        altre = [n for n in schede_di_rete() if n != r["scheda"]]
        r["scheda_wan"] = altre[0] if altre else None
    uuid = {k: leggi("blkid", "-s", "UUID", "-o", "value", p[k]) for k in ("efi", "sistema", "dati")}
    pid_swap = leggi("blkid", "-s", "PARTUUID", "-o", "value", p["swap"])
    scrivi("/etc/crypttab", f"cswap PARTUUID={pid_swap} /dev/urandom swap,cipher=aes-xts-plain64,size=512\n", 0o600)
    scrivi("/etc/fstab", f"UUID={uuid['sistema']} / ext4 errors=remount-ro 0 1\nUUID={uuid['efi']} /boot/efi vfat umask=0077 0 1\n"
           "/dev/mapper/cswap none swap sw 0 0\n")
    scrivi("/etc/eduwisp-data.conf", f"DISCO=/dev/disk/by-uuid/{uuid['dati']}\nCARTELLE=\"{' '.join(cart)}\"\n")
    nome = r["sito"].split(".")[0]
    scrivi("/etc/hostname", r["sito"] + "\n")
    scrivi("/etc/hosts", f"127.0.0.1 localhost\n{r['ip'].split('/')[0]} {r['sito']} {nome}\n::1 localhost ip6-localhost ip6-loopback\n")
    scrivi("/etc/network/interfaces",
           genera_interfaces(r["scheda"], r["ip"], r["gateway"],
                             scheda_wan=r.get("scheda_wan"), ip_wan=r.get("ip_wan")))
    scrivi("/etc/resolv.conf", "".join(f"nameserver {d}\n" for d in r["dns"].split()))
    scrivi("/etc/default/keyboard", f'XKBMODEL="pc105"\nXKBLAYOUT="{r.get("tastiera", "it")}"\n')
    scrivi("/etc/machine-id", "")
    scrivi("/etc/initramfs-tools/conf.d/resume", "RESUME=none\n")


def politica_tpm():
    """Con UEFI la chiave si apre solo se Secure Boot e le sue chiavi non cambiano (PCR 7)."""
    return json.dumps({"pcr_bank": "sha256", "pcr_ids": "7"} if os.path.isdir("/sys/firmware/efi") else {})


def motivo():
    with open(REGISTRO) as f:
        ultime = [x.strip() for x in f.read().splitlines()[-4:] if x.strip()]
    return "non riuscito: " + " / ".join(ultime)[-300:]


def sblocco(r, p, codice):
    """Lega la partizione dei dati al TPM o al servizio Tang. Se non riesce, si continua: resta il codice."""
    if r["apertura"] == "tpm":
        try:
            esegui("clevis", "luks", "bind", "-y", "-k", "-", "-d", p["dati"], "tpm2", politica_tpm(), ingresso=codice)
            return "tpm"
        except subprocess.CalledProcessError:
            return motivo()
    if r["apertura"] != "tang":
        return "codice"
    i = ipaddress.IPv4Interface(r["ip"])
    subprocess.run(["ip", "addr", "add", str(i), "dev", r["scheda"]], capture_output=True)
    try:
        for tentativo in range(5):
            try:
                esegui("curl", "-fsS", "-m", "5", "-o", "/dev/null", r["tang"] + "/adv")
                break
            except subprocess.CalledProcessError:
                time.sleep(3)
        esegui("clevis", "luks", "bind", "-y", "-k", "-", "-d", p["dati"], "tang", json.dumps({"url": r["tang"]}), ingresso=codice)
        return "rete"
    except subprocess.CalledProcessError:
        return motivo()
    finally:
        subprocess.run(["ip", "addr", "del", str(i), "dev", r["scheda"]], capture_output=True)


def avvio_del_sistema(disco):
    for d in ("dev", "proc", "sys", "run"):
        esegui("mount", "--rbind", "/" + d, f"{T}/{d}")
        esegui("mount", "--make-rslave", f"{T}/{d}")
    dentro("ssh-keygen", "-A")
    os.makedirs(T + "/boot/grub", exist_ok=True)
    esegui("cp", "-r", T + "/usr/share/eduwisp/grub", T + "/boot/grub/eduwisp")
    scrivi("/etc/default/grub", 'GRUB_DEFAULT=0\nGRUB_TIMEOUT=3\nGRUB_DISTRIBUTOR="EduWISP"\n'
           'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\nGRUB_CMDLINE_LINUX=""\nGRUB_DISABLE_OS_PROBER=true\n'
           "GRUB_GFXMODE=1024x768,auto\nGRUB_THEME=/boot/grub/eduwisp/theme.txt\n")
    dentro("update-initramfs", "-u", "-k", "all")
    dentro("grub-install", "--target=i386-pc", "--recheck", disco)
    # Percorso standard di UEFI, firmato per Secure Boot: funziona senza voci nella memoria della scheda.
    dentro("grub-install", "--target=x86_64-efi", "--efi-directory=/boot/efi", "--removable", "--uefi-secure-boot", "--no-nvram",
           "--bootloader-id=debian")  # il GRUB firmato cerca la configurazione in EFI/debian
    dentro("update-grub")


def servizi(r, codice, sblocco, serv):
    """Apertura dei dati a ogni avvio, primo avvio e risposte (queste solo sui dati cifrati)."""
    esegui("cp", "-r", INSTALLA, T + "/opt/eduwisp-install")
    pa = T + "/opt/eduwisp-install/first-boot"
    esegui("chmod", "0755", pa + "/configure.sh")
    esegui("install", "-m", "0755", pa + "/eduwisp-data", T + "/usr/local/sbin/eduwisp-data")
    for u in ("eduwisp-first-boot.service", "eduwisp-data.service"):
        esegui("install", "-m", "0644", f"{pa}/{u}", T + "/etc/systemd/system/" + u)
    for s in serv:
        scrivi(f"/etc/systemd/system/{s}.service.d/10-eduwisp-data.conf", "[Unit]\nConditionPathIsMountPoint=/srv/dati\n")
    dentro("systemctl", "enable", "eduwisp-data.service", "eduwisp-first-boot.service")
    # Pannello di gestione (ADR-0033): utente admin con la password di root scelta in installazione.
    dentro("/usr/local/sbin/eduwisp-management", "utente", "iniziale", "admin", ingresso=r["root"] + "\n")
    # La password di root è quella scelta dall'amministratore: niente cambio forzato al primo accesso.
    scrivi("/var/lib/eduwisp-install/password-cambiata", "", 0o600)
    base = "/var/lib/eduwisp-install/risposte"
    os.makedirs(T + base, mode=0o700, exist_ok=True)
    # Risposte sempre presenti; i campi per-componente solo se c'è quel componente.
    for k in ("componenti", "sito", "esposizione", "proxy", "amministrazione", "porta", "apertura", "tang", "email", "utente", "password"):
        scrivi(f"{base}/{k}", str(r.get(k, "")), 0o600)
    for k in ("sito_scuola", "sito_famiglia", "demo", "tls_metodo", "tls_cert", "tls_key",
              "acme_email", "dns_provider", "dns_credenziali"):
        if r.get(k):
            scrivi(f"{base}/{k}", str(r[k]), 0o600)
    for k in ("rp_sites", "bk_clients"):
        if r.get(k):
            # Liste: il configure.sh le rilegge come JSON.
            scrivi(f"{base}/{k}", r[k] if isinstance(r[k], str) else json.dumps(r[k]), 0o600)
    scrivi(f"{base}/sblocco", sblocco, 0o600)
    scrivi("/var/lib/eduwisp-install/EDUWISP-CREDENZIALI.txt",
           "EduWISP — credenziali di questo server\n"
           "Copiale FUORI dal server e conservale al sicuro; poi puoi cancellare il file:\n"
           "  shred -u /root/EDUWISP-CREDENZIALI.txt\n\n"
           f"[Dati cifrati] codice di recupero (se l'apertura automatica non funziona):\n  {codice}\n\n"
           "[Root] la password è quella scelta durante l'installazione.\n\n"
           "[Dove accedere]\n" + "\n".join(checks.accessi(r)) + "\n", 0o600)
    os.symlink("/var/lib/eduwisp-install/EDUWISP-CREDENZIALI.txt", T + "/root/EDUWISP-CREDENZIALI.txt")


def chiudi_disco():
    """Tutto scritto e smontato prima del riavvio."""
    for d in ("run", "sys", "proc", "dev"):
        esegui("umount", "-R", "-l", f"{T}/{d}")
    esegui("umount", "-R", T)
    esegui("sync")
    try:
        esegui("cryptsetup", "close", "eduwisp_dati")
    except subprocess.CalledProcessError:
        pass  # lo chiude il riavvio: i dati sono già scritti


def installa():
    with open("/proc/cmdline") as f:
        if os.geteuid() or "eduwisp.installer" not in f.read().split() or not os.path.exists(SISTEMA):
            di(0, "Si può usare solo dall'immagine avviabile EduWISP.")
            return 1
    os.umask(0o022)
    r = json.load(sys.stdin)
    r.setdefault("tang", "")
    r.setdefault("apertura", "tang" if r["tang"] else "mano")
    r.setdefault("componenti", "school family")  # compatibilità con l'ISO solo-app
    for controllo in (checks.componenti, checks.disco, checks.rete, checks.sito, checks.accesso,
                      checks.tang, checks.amministratore, checks.proxy_siti, checks.certificato):
        errore = controllo(r)
        if errore:
            di(0, errore)
            return 1
    comp = r["componenti"].split()
    cart, serv = cartelle(comp), unita(comp)
    codice = "-".join("".join(secrets.choice(ALFABETO) for _ in range(5)) for _ in range(5))
    try:
        di(5, "Preparazione del disco e cifratura dei dati")
        p = prepara_disco(r["disco"], codice)
        di(20, "Copia del sistema")
        copia_sistema()
        monta_dati(cart)
        di(65, "Rete e nome del server")
        configura(r, p, cart)
        di(70, "Apertura automatica dei dati")
        apertura = sblocco(r, p, codice)
        di(75, "Avvio del sistema")
        avvio_del_sistema(r["disco"])
        dentro("chpasswd", ingresso=f"root:{r['root']}\n")
        di(92, "Ultimi passi")
        servizi(r, codice, apertura, serv)
        esegui("sync")
        chiudi_disco()
    except (subprocess.CalledProcessError, OSError, RuntimeError) as e:
        passo = " ".join(e.cmd[:3]) if isinstance(e, subprocess.CalledProcessError) else str(e)
        di(0, f"errore in: {passo}")
        return 1
    di(100, "Installazione completata", codice=codice, sblocco=apertura)
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["installa"]:
        sys.exit(installa())
    if sys.argv[1:] == ["riavvia"]:
        with open("/proc/cmdline") as f:
            if "eduwisp.installer" in f.read().split():
                # Riavvio ordinato (niente --force): così live-boot, nell'initramfs di shutdown,
                # smonta ed espelle il supporto di installazione (come fa Debian). Senza l'espulsione
                # il firmware ripartirebbe dalla ISO invece che dal disco appena installato.
                subprocess.run(["systemctl", "reboot"], check=False)
