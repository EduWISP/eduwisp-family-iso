<p align="center"><img src="https://raw.githubusercontent.com/EduWISP/.github/main/branding/eduwisp-mark.svg" alt="EduWISP" height="72"></p>

# eduwisp-family-iso

**ISO di installazione di EduWISP Family** · *Family server installation ISO*

Immagine avviabile con un installatore grafico guidato: cifra i dati e installa il server del controllo familiare EduWISP su Debian 13.

> 🧪 **Versione alpha, non per la produzione.** Solo dati di esempio, mai dati veri di minori.

🇬🇧 *Bootable image with a guided graphical installer: encrypts the disk and installs the EduWISP family control server on Debian 13. **Alpha, not for production: example data only.** The installer is in Italian for now.*

## Installare / Install

Requisiti: PC o VM a 64 bit, 2 CPU, 4 GB di RAM, **un solo disco** da 40 GB (minimo 20), Internet. In una VM servono backup, per esempio con Proxmox Backup Server; su hardware serve almeno un RAID 1. BIOS o UEFI, anche con **Secure Boot** attivo.

1. Scarica dalle [release](https://github.com/EduWISP/eduwisp-family-iso/releases) la ISO e il file `.asc`, poi verifica la **firma di EduWISP**:
   ```bash
   gpg --import chiave-rilasci.asc      # da questo repository
   gpg --verify eduwisp-family-*.iso.asc eduwisp-family-*.iso
   ```
   Impronta della chiave: `4581 2A28 3534 41A7 D49E  637B E7FE 0850 F550 CB95`. La firma si mette a mano, dopo aver provato la ISO: la CI non ha la chiave.
2. Avvia dalla ISO e rispondi: disco, rete (a mano), dominio, IP pubblico o reverse proxy, rete di amministrazione, porta SSH, apertura dei dati, amministratore.
3. **Scrivi il codice dei dati e conservalo fuori dal server:** serve quando l'apertura automatica non funziona.
4. Togli la ISO e riavvia. Il primo avvio installa tutto da solo in circa 10 minuti.

**Avvio e dati:** il sistema non è cifrato e si avvia sempre da solo. I dati delle famiglie (database, chiavi, certificato, log) stanno in una partizione cifrata (LUKS2). All'avvio si aprono in uno di questi modi, scelto nell'installatore:

| Modo | Come | Limiti |
|---|---|---|
| **TPM** (predefinito se c'è un TPM 2.0) | La chiave è legata al TPM di questo server; con UEFI anche allo stato di Secure Boot (PCR 7) | Protegge il disco portato via o copiato da solo, non il server intero. In una VM lo stato del TPM sta sull'host (su Proxmox: *TPM State* v2.0) |
| **Tang** | Un servizio [Tang](https://github.com/latchset/tang) su un'altra macchina della rete interna, mai su una esposta a Internet | Serve un'altra macchina accesa |
| **A mano** | `eduwisp-dati` con il codice, anche via SSH | Un intervento a ogni avvio |

Se l'apertura automatica non riesce, i servizi di EduWISP non partono e i dati restano chiusi finché non scrivi `eduwisp-dati` con il codice. Si cambia modo con `eduwisp-dati collega tpm`, `eduwisp-dati collega http://IP:porta` o `eduwisp-dati scollega`. Chi amministra l'host mentre la VM è accesa può comunque arrivare ai dati.

Con i dati chiusi le cartelle dove si montano sono **immutabili** (`chattr +i`): nessun servizio, nemmeno partito per errore, può scriverci dati in chiaro.

**Pannello web di gestione** ([ADR-0033](https://github.com/EduWISP/docs/blob/main/docs/decisioni/0033-pannello-web-di-gestione.md)): `https://IP:9443`, raggiungibile **solo dalla rete di amministrazione** (firewall più controllo nel programma). Per ora è in sola lettura: dati cifrati, sistema, dischi, backup, certificato, aggiornamenti e servizi. Si entra con l'utente `admin` e la password di root scelta nell'installatore. Al primo accesso il pannello obbliga a sceglierne una nuova e a collegare un'app di autenticazione (TOTP). Altri utenti: `eduwisp-gestione utente aggiungi NOME`. L'impronta del certificato del pannello compare sulla console.

**Per chi amministra:** all'accesso compaiono il logo, il riepilogo del server (nome, IP, disco di sistema e disco dei dati) e lo stato dei dati. Ci sono prompt colorato (root in rosso), cronologia lunga con data e ora, vim, screen, htop, strumenti di rete e `up2date` per aggiornare tutto. Nessun compilatore o strumento di sviluppo. I file stanno in [`amministrazione/`](amministrazione).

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
| `gestione/` | Pannello web di gestione (ADR-0033): un solo file Python, senza dipendenze esterne |
| `amministrazione/` | Logo e riepilogo all'accesso, prompt, vim, screen, `up2date` |
| `installatore-eduwisp/motore.py` | Partizioni, dati cifrati (LUKS2) con apertura dal TPM o da Tang, copia del sistema, avvio. Si rifiuta di partire fuori dalla ISO |
| `primo-avvio/` | Applica il ruolo, distrugge le risposte e prepara il primo accesso (`eduwisp-start-config`) |

## Licenza / License

**AGPL-3.0-or-later**, con termini aggiuntivi (sezione 7): vedi [LICENSE](LICENSE) e [NOTICE.md](NOTICE.md). I contributi richiedono il DCO (`git commit -s`).
