#!/bin/bash
# Primo avvio: installa i componenti scelti nell'installatore, senza altre domande.
# Combinazioni valide (answers.py): Scuola e/o Famiglia (app), Proxy da solo, Backup da solo.
set -euo pipefail
BASE=/opt/eduwisp-install
STATO=/var/lib/eduwisp-install
R=$STATO/risposte
REGISTRO=/var/lib/eduwisp-install/registro.log
CERT=/etc/ssl/eduwisp
umask 077
leggi() { cat "$R/$1" 2>/dev/null || true; }

COMPONENTI=$(leggi componenti)
[ -n "$COMPONENTI" ] || COMPONENTI="school family"   # ISO storica solo-app
ha() { [[ " $COMPONENTI " == *" $1 "* ]]; }

# Nome leggibile dei componenti, per i messaggi.
ETICHETTA=""
ha school && ETICHETTA+="Scuola "
ha family && ETICHETTA+="Famiglia "
ha proxy && ETICHETTA+="Proxy "
ha backup && ETICHETTA+="Backup "

# Solo i nostri messaggi sulla schermata: niente righe del kernel né di systemd.
dmesg -n 1 || true
kill -s SIGRTMIN+21 1 || true
clear 2>/dev/null || true
echo "EduWISP ($ETICHETTA), versione beta: installazione in corso (circa 10 minuti)."
echo "Registro: $REGISTRO"

for _ in $(seq 1 30); do curl -fsS --max-time 5 -o /dev/null https://github.com && break; sleep 4; done

# Porta SSH scelta nell'installatore: il ruolo apre solo quella nel firewall.
PORTA=$(leggi porta)
if [ -n "$PORTA" ] && [ "$PORTA" != 22 ]; then
  echo "Port $PORTA" > /etc/ssh/sshd_config.d/05-eduwisp-porta.conf
  chmod 0644 /etc/ssh/sshd_config.d/05-eduwisp-porta.conf
  sshd -t && systemctl restart ssh
fi

SBLOCCO="codice dei dati (eduwisp-data) a ogni avvio"
case "$(leggi sblocco)" in
  tpm) SBLOCCO="con il TPM di questo server; se non riesce: eduwisp-data" ;;
  rete) SBLOCCO="dal servizio Tang $(leggi tang); se non risponde: eduwisp-data" ;;
  "non riuscito"*) SBLOCCO="automatica NON attiva: eduwisp-data a ogni avvio (vedi eduwisp-data collega)" ;;
esac

SITO=$(leggi sito)
AMMINISTRAZIONE=$(leggi amministrazione)  # servono anche dopo, quando le risposte sono già cancellate
SITO_SCUOLA=$(leggi sito_scuola)
SITO_FAMIGLIA=$(leggi sito_famiglia)

# Certificato autofirmato per i server applicativi: copre tutti i domini scelti (SAN).
# Va bene per provare dal browser; le app non lo accettano. Proxy e Backup non lo usano.
if ha school || ha family; then
  mkdir -p "$CERT"
  if [ ! -s "$CERT/sito.key" ]; then
    SAN="DNS:$SITO"
    [ -n "$(leggi sito_scuola)" ] && SAN="$SAN,DNS:$(leggi sito_scuola)"
    [ -n "$(leggi sito_famiglia)" ] && SAN="$SAN,DNS:$(leggi sito_famiglia)"
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
      -keyout "$CERT/sito.key" -out "$CERT/sito.pem" -subj "/CN=$SITO" -addext "subjectAltName=$SAN" 2>/dev/null
  fi
fi

VARS=$(mktemp -p /dev/shm XXXXXX.json)
trap 'shred -u "$VARS" 2>/dev/null || true' EXIT
python3 - "$R" "$CERT" > "$VARS" <<'P'
import json, os, sys

cartella, cert = sys.argv[1:]


def leggi(nome):
    p = os.path.join(cartella, nome)
    return open(p).read().strip("\n") if os.path.exists(p) else ""


def lista_json(nome):
    t = leggi(nome).strip()
    return json.loads(t) if t else []


componenti = (leggi("componenti") or "school family").split()
esposizione = leggi("esposizione")

v = {
    "componenti": componenti,
    "environment_notice": "Versione beta: solo dati di esempio, mai dati veri",
    "admin_networks": [leggi("amministrazione")],
    "ssh_port": int(leggi("porta") or 22),
    "exposure": esposizione or "pubblico",
    "admin_user": leggi("utente"),
    "admin_email": leggi("email"),
    "admin_password": leggi("password"),
}
if esposizione == "proxy":
    v["proxy_addresses"] = [leggi("proxy")]

# Server applicativi (Scuola/Famiglia).
if "school" in componenti or "family" in componenti:
    v["tls_certificate"] = cert + "/sito.pem"
    v["tls_certificate_key"] = cert + "/sito.key"
if "school" in componenti:
    v["sito_scuola"] = leggi("sito_scuola") or leggi("sito")
    # Dati di esempio (liceo dimostrativo) solo in beta, con ambiente di prova dichiarato.
    v["demo_data"] = leggi("demo") == "sì"
if "family" in componenti:
    v["sito_famiglia"] = leggi("sito_famiglia") or leggi("sito")

# Proxy (bordo): i siti pubblicati con i rispettivi backend.
if "proxy" in componenti:
    v["rp_sites"] = lista_json("rp_sites")

# Backup: gli archivi stanno sul disco principale (cifrato); solo i server autorizzati, se già noti.
if "backup" in componenti:
    v["bk_clients"] = lista_json("bk_clients")

json.dump(v, sys.stdout)
P

# Il registro resta riservato; il resto dell'installazione usa i permessi normali, altrimenti
# l'utente di servizio non può leggere i propri programmi.
: > "$REGISTRO"
umask 022
if ANSIBLE_ROLES_PATH=$BASE ANSIBLE_NOCOLOR=1 ANSIBLE_PIPELINING=1 ansible-playbook -i localhost, -c local \
    -e ansible_python_interpreter=/usr/bin/python3 -e "@$VARS" "$BASE/first-boot/install.yml" 2>&1 | tee "$REGISTRO" | grep --line-buffered -E '^(TASK|PLAY)'; then
  find "$R" -type f -exec shred -u {} +
  rmdir "$R"
  touch "$STATO/fatto"
  # Credenziali generate durante l'installazione (passphrase Borg, servono a ripristinare):
  # aggiunte al file da copiare fuori dal server e poi cancellare.
  CRED=$STATO/EDUWISP-CREDENZIALI.txt
  if [ -f "$CRED" ]; then
    for i in school:Scuola family:Famiglia; do
      pf=/etc/${i%%:*}/borg_passphrase
      [ -s "$pf" ] && printf '[Backup Borg · %s] passphrase per ripristinare gli archivi:\n  %s\n\n' "${i##*:}" "$(cat "$pf")" >> "$CRED"
    done
  fi
  IP=$(hostname -I | awk '{print $1}')
  # Primo accesso obbligatorio via SSH: si apre solo adesso, a firewall attivo.
  install -m 0755 "$BASE/first-boot/eduwisp-start-config" /usr/local/sbin/eduwisp-start-config
  install -m 0644 "$BASE"/first-boot/eduwisp-first-login.{service,timer} /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable eduwisp-first-login.service
  eduwisp-start-config riapri
  # Pannello web di gestione (ADR-0033): stesse reti di SSH, certificato proprio.
  python3 -c 'import json, sys; print(json.dumps({"porta": 9443, "reti": [sys.argv[1]], "nome": sys.argv[2], "sito": sys.argv[2]}))' \
    "$AMMINISTRAZIONE" "$SITO" > /etc/eduwisp-management/conf.json
  chmod 0644 /etc/eduwisp-management/conf.json
  PANNELLO=$(eduwisp-management certificato)
  systemctl enable --now eduwisp-management.service
  PORTA=$(sshd -T | awk '$1 == "port" {print $2; exit}')
  IMPRONTA=$(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub | awk '{print $2}')
  # Istruzioni del primo accesso: le toglie eduwisp-start-config quando è concluso.
  mkdir -p /etc/issue.d
  cat > /etc/issue.d/eduwisp-first-login.issue <<F
PRIMO ACCESSO entro 24 ore, dalla rete di amministrazione:  ssh -p $PORTA root@$IP
Impronta del server (ED25519): $IMPRONTA
Scaduto? Entra qui come root e scrivi: eduwisp-start-config riapri

F
  # Righe di identità dei server applicativi (indirizzo web).
  WEB=""
  [ -n "$SITO_SCUOLA" ] && WEB="$WEB   Scuola:   https://$SITO_SCUOLA\n"
  [ -n "$SITO_FAMIGLIA" ] && WEB="$WEB   Famiglia: https://$SITO_FAMIGLIA\n"
  cat > /etc/issue <<F

EduWISP ($ETICHETTA) beta   server $SITO   IP $IP
$(printf "%b" "$WEB")Solo dati di esempio. Certificato autofirmato: il browser avvisa e le app non si collegano.
Credenziali e codice dei dati: /root/EDUWISP-CREDENZIALI.txt (copiale fuori dal server)
Apertura dei dati all'avvio: $SBLOCCO
Pannello di gestione: https://$IP:9443  (utente admin, la password di root scelta nell'installatore)
Impronta del pannello (SHA-256): $PANNELLO

F
  cat /etc/issue
else
  echo "Installazione non riuscita. Registro: $REGISTRO. Al prossimo avvio si riprova."
  exit 1
fi
