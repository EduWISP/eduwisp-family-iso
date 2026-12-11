# Changelog — eduwisp-family-iso

## Non rilasciato / Unreleased

- Passaggio a **beta** (1.0.0-beta.1), allineata ad app e piattaforma; restano gli avvisi «non per la produzione» e «solo dati di esempio». / *Moved to beta (1.0.0-beta.1), aligned with apps and platform; non-production and example-data warnings remain.*

- Nomi tecnici in inglese: file, cartelle, moduli, comandi, servizi e percorsi ora in inglese (`build.sh`, `first-boot/`, `management/`, `administration/`, `eduwisp-installer/`, `branding/`, comandi `eduwisp-data`/`eduwisp-management`); la prosa e i messaggi restano in italiano. / *Technical names (files, dirs, modules, commands, services, paths) are now in English; Italian prose and messages unchanged.*
- Versione alpha: installatore grafico guidato, disco cifrato con codice generato, rete manuale, reverse proxy facoltativo, installazione automatica al primo avvio. / *Alpha: guided graphical installer, encrypted disk with generated code, automatic first boot.*
- Primo accesso SSH obbligatorio: nuova password, chiave provata, poi solo chiave; scade dopo 24 ore. / *Mandatory first SSH login: new password, tested key, then keys only; expires after 24 hours.*
- La ISO si avvia anche con Secure Boot attivo, con shim, GRUB e kernel firmati da Debian. / *The ISO boots with Secure Boot enabled.*
- Nome: EduWISP Family (al posto di «famiglia») in menu, installatore, file e volume. / *Renamed to EduWISP Family.*
- «Mostra le password» nella pagina dell'amministratore. / *Show passwords toggle.*
- Sblocco del disco dalla rete (Tang), facoltativo, con il codice come riserva. La porta SSH scelta vale anche per il servizio, non solo per il firewall. / *Optional network-bound disk unlock (Tang); SSH port fix.*
- Sistema in chiaro che si avvia da solo; dati in una partizione cifrata aperta dallo sblocco dalla rete o con `eduwisp-data`; swap cifrato con chiave casuale. / *Unencrypted system that always boots; encrypted data partition unlocked via Tang or eduwisp-data.*
- Apertura dei dati con il TPM 2.0 (con UEFI legata a Secure Boot, PCR 7), predefinita quando c'è un TPM; in alternativa Tang o a mano. `eduwisp-data collega tpm` e `eduwisp-data scollega`. / *TPM 2.0 data unlock (PCR 7 with UEFI), default when a TPM is present; Tang or manual as alternatives.*
- Per chi amministra: accesso con logo EduWISP e riepilogo (nome, IP, dischi, stato dei dati), prompt colorato (root in rosso), cronologia lunga con data, vim, screen, htop e strumenti di rete, comando `up2date`. Nessun compilatore. / *Admin comforts: branded login summary, coloured prompt, history, vim, screen, network tools, up2date.*
- Con i dati chiusi le cartelle sotto i punti di montaggio sono immutabili: nessun servizio può scriverci in chiaro. Il server family non pubblica il DPC né l'app Studente della scuola. / *Mount points are immutable while data is locked; no school DPC on the family server.*
- Pannello web di gestione in sola lettura (ADR-0033) su `https://IP:9443`, solo dalla rete di amministrazione: stato di dati cifrati, sistema, dischi, backup, certificato, aggiornamenti e servizi. Utente `admin` con la password di root dell'installatore; al primo accesso si cambia e si collega l'app di autenticazione (TOTP). Solo libreria standard di Python, servizio senza privilegi e con le protezioni di systemd. / *Read-only web management panel (ADR-0033), admin network only, password plus TOTP, first-login password change.*
