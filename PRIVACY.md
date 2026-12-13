# Privacy — eduwisp-iso

L'installatore non invia dati a EduWISP. Si collega solo a Debian, GitHub, PyPI e al servizio di regole di Suricata per scaricare il software; se lo chiedi, scarica le chiavi pubbliche di un utente GitHub.

Password e risposte restano in memoria e sul disco cifrato; il primo avvio le distrugge. Chiave di cifratura e credenziali restano in `/root/EDUWISP-CREDENZIALI.txt`, leggibili solo da root, finché non li cancelli (copiali prima fuori dal server).

🇬🇧 *The installer sends no data to EduWISP. Answers stay in memory and on the encrypted disk and are destroyed after first boot.*
