<p align="center"><img src="https://raw.githubusercontent.com/EduWISP/.github/main/branding/eduwisp-mark.svg" alt="EduWISP" height="72"></p>

# eduwisp-family-iso

**ISO di installazione del server famiglia** · *Family server installation ISO*

Immagine avviabile con un installatore grafico guidato: cifra il disco e installa il server del controllo familiare EduWISP su Debian 13.

> 🧪 **Versione alpha, non per la produzione.** Solo dati di esempio, mai dati veri di minori.

🇬🇧 *Bootable image with a guided graphical installer: encrypts the disk and installs the EduWISP family control server on Debian 13. **Alpha, not for production: example data only.** The installer is in Italian for now.*

## Installare / Install

Requisiti: PC o VM a 64 bit, 2 CPU, 4 GB di RAM, **un solo disco** da 40 GB (minimo 20), Internet. In una VM servono backup, per esempio con Proxmox Backup Server; su hardware serve almeno un RAID 1. BIOS o UEFI, anche con **Secure Boot** attivo.

1. Scarica dalle [release](https://github.com/EduWISP/eduwisp-family-iso/releases) la ISO e il file `.asc`, poi verifica la **firma di EduWISP**:
   ```bash
   gpg --import chiave-rilasci.asc      # da questo repository
   gpg --verify eduwisp-famiglia-*.iso.asc eduwisp-famiglia-*.iso
   ```
   Impronta della chiave: `4581 2A28 3534 41A7 D49E  637B E7FE 0850 F550 CB95`. La firma si mette a mano, dopo aver provato la ISO: la CI non ha la chiave.
2. Avvia dalla ISO e rispondi: disco, rete (a mano), dominio, IP pubblico o reverse proxy, rete di amministrazione e porta SSH, amministratore.
3. **Scrivi il codice del disco e conservalo fuori dal server:** serve a ogni avvio.
4. Togli la ISO e riavvia. Il primo avvio installa tutto da solo in circa 10 minuti.

Il certificato iniziale è autofirmato: il browser avvisa e **le app non si collegano** finché non ne metti uno valido in `/etc/ssl/eduwisp/` (`sito.pem` e `sito.key`).

## Primo accesso / First login

Entro **24 ore**, da un PC della rete di amministrazione: `ssh root@IP`, con la password di root scelta nell'installatore. Confronta l'impronta con quella sulla console. Parte `eduwisp-start-config`, che non dà una shell finché non hai:

1. scelto una nuova password di root;
2. aggiunto la tua chiave SSH pubblica (incollata, oppure `github:UTENTE`);
3. **provato la chiave** da una seconda finestra.

Poi SSH accetta solo la chiave. Tempo scaduto? Dalla console, come root: `eduwisp-start-config riapri`. Non esiste una password uguale per tutti i server.

🇬🇧 *Within 24 hours, from the admin network, log in with the root password chosen in the installer. A mandatory script makes you change it, add and test your SSH key, then turns password login off. There is no shared default password.*

## Costruire / Build

```bash
sudo apt install mmdebstrap squashfs-tools grub-pc-bin grub-common xorriso mtools dosfstools git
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
| `primo-avvio/` | Applica il ruolo, distrugge le risposte e prepara il primo accesso (`eduwisp-start-config`) |

## Licenza / License

**AGPL-3.0-or-later**, con termini aggiuntivi (sezione 7): vedi [LICENSE](LICENSE) e [NOTICE.md](NOTICE.md). I contributi richiedono il DCO (`git commit -s`).
