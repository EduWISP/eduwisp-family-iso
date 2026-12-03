<p align="center"><img src="https://raw.githubusercontent.com/EduWISP/.github/main/branding/eduwisp-mark.svg" alt="EduWISP" height="72"></p>

# eduwisp-family-iso

**ISO di installazione del server famiglia** · *Family server installation ISO*

Immagine avviabile con un installatore grafico guidato: cifra il disco e installa il server del controllo familiare EduWISP su Debian 13.

> 🧪 **Versione alpha, non per la produzione.** Solo dati di esempio, mai dati veri di minori.

🇬🇧 *Bootable image with a guided graphical installer: encrypts the disk and installs the EduWISP family control server on Debian 13. **Alpha, not for production: example data only.** The installer is in Italian for now.*

## Installare / Install

Requisiti: PC o VM a 64 bit, 2 CPU, 4 GB di RAM, **un solo disco** da 40 GB (minimo 20), Internet. In una VM servono backup, per esempio con Proxmox Backup Server; su hardware serve almeno un RAID 1. UEFI o BIOS; in UEFI disattiva Secure Boot per avviare la ISO.

1. Scarica la ISO dalle [release](https://github.com/EduWISP/eduwisp-family-iso/releases) e controlla l'impronta: `sha256sum -c *.sha256`.
2. Avvia dalla ISO e rispondi: disco, rete (a mano), dominio, IP pubblico o reverse proxy, accesso SSH, amministratore.
3. **Scrivi il codice del disco e conservalo fuori dal server:** serve a ogni avvio.
4. Togli la ISO e riavvia. Il primo avvio installa tutto da solo in circa 10 minuti.

Il certificato iniziale è autofirmato: il browser avvisa e **le app non si collegano** finché non ne metti uno valido in `/etc/ssl/eduwisp/` (`sito.pem` e `sito.key`).

## Costruire / Build

```bash
sudo apt install mmdebstrap squashfs-tools grub-pc-bin grub-efi-amd64-bin xorriso mtools git
git clone https://github.com/EduWISP/ansible-eduwisp
sudo ./costruisci.sh ansible-eduwisp "$(cat RUOLO)"
```

I pacchetti arrivano da Debian e apt ne verifica le firme. `RUOLO` fissa il commit del ruolo [`ansible-eduwisp`](https://github.com/EduWISP/ansible-eduwisp).

## Com'è fatta / Layout

| Percorso | Contenuto |
|---|---|
| `installatore-eduwisp/interfaccia.py` | Schermate (GTK 3) |
| `installatore-eduwisp/risposte.py` | Controllo delle risposte, con test |
| `installatore-eduwisp/motore.py` | Cifratura (LUKS2 e LVM), copia del sistema, avvio. Si rifiuta di partire fuori dalla ISO |
| `primo-avvio/` | Applica il ruolo e poi distrugge le risposte |

## Licenza / License

**AGPL-3.0-or-later**, con termini aggiuntivi (sezione 7): vedi [LICENSE](LICENSE) e [NOTICE.md](NOTICE.md). I contributi richiedono il DCO (`git commit -s`).
