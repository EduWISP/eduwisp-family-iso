#!/bin/bash
# Primo avvio: installa EduWISP con le risposte date nell'installatore, senza altre domande.
set -euo pipefail
BASE=/opt/eduwisp-install
STATO=/var/lib/eduwisp-install
R=$STATO/risposte
REGISTRO=/var/lib/eduwisp-install/registro.log
CERT=/etc/ssl/eduwisp
umask 077
leggi() { cat "$R/$1" 2>/dev/null || true; }

# Solo i nostri messaggi sulla schermata: niente righe del kernel né di systemd.
dmesg -n 1 || true
kill -s SIGRTMIN+21 1 || true
clear 2>/dev/null || true
echo "EduWISP Family, versione beta: installazione in corso (circa 10 minuti)."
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

# Certificato autofirmato: va bene per provare dal browser, le app non lo accettano.
SITO=$(leggi sito)
AMMINISTRAZIONE=$(leggi amministrazione)  # serve anche dopo, quando le risposte sono già cancellate
mkdir -p "$CERT"
if [ ! -s "$CERT/sito.key" ]; then
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
    -keyout "$CERT/sito.key" -out "$CERT/sito.pem" -subj "/CN=$SITO" -addext "subjectAltName=DNS:$SITO" 2>/dev/null
fi

VARS=$(mktemp -p /dev/shm XXXXXX.json)
trap 'shred -u "$VARS" 2>/dev/null || true' EXIT
python3 - "$R" "$CERT" > "$VARS" <<'P'
import json, os, sys

cartella, cert = sys.argv[1:]


def leggi(nome):
    p = os.path.join(cartella, nome)
    return open(p).read().strip("\n") if os.path.exists(p) else ""


v = {
    "eduwisp_domains": [leggi("sito")],
    "eduwisp_environment_notice": "Versione beta: solo dati di esempio, mai dati veri",
    "eduwisp_family_instance_separate": True,
    "eduwisp_demo_data": False,
    "eduwisp_admin_networks": [leggi("amministrazione")],
    "eduwisp_fail2ban_ignoreip": [leggi("amministrazione")],
    "eduwisp_ssh_port": int(leggi("porta")),
    "eduwisp_ssh_allow_users": ["root"],
    "eduwisp_ssh_admin_only": True,
    # Pannello web di gestione (ADR-0033): solo dalla rete di amministrazione.
    "eduwisp_admin_only_ports": [9443],
    "eduwisp_tls_certificate": cert + "/sito.pem",
    "eduwisp_tls_certificate_key": cert + "/sito.key",
    "eduwisp_admin_user": leggi("utente"),
    "eduwisp_admin_email": leggi("email"),
    "eduwisp_admin_password": leggi("password"),
    # Il server family non distribuisce il DPC né l'app Studente: sono della scuola.
    "eduwisp_android_dpc_apk": "",
    "eduwisp_android_student_app_apk": "",
    "eduwisp_android_dpc": {"component_name": "", "download_url": "", "signature_checksum": ""},
    # Difesa in profondità: CrowdSec (ADR-0025). Server indipendente = è lui il bordo,
    # quindi rileva, decide (LAPI locale) e BLOCCA in locale, con protezione reale attiva.
    # Reti private e crawler legittimi sono in whitelist: la LAN di casa non viene bloccata.
    "eduwisp_crowdsec_enabled": True,
    "eduwisp_crowdsec_is_lapi": True,
    "eduwisp_crowdsec_lapi_listen": "127.0.0.1",
    "eduwisp_crowdsec_bouncer_local": True,
    "eduwisp_crowdsec_enforce": True,
}
if leggi("esposizione") == "proxy":
    v["eduwisp_proxy_addresses"] = [leggi("proxy")]
    v["eduwisp_proxy_only"] = True
    # Dietro proxy il bordo è il proxy: qui solo rilevamento, il blocco lo fa il proxy.
    v["eduwisp_crowdsec_bouncer_local"] = False
json.dump(v, sys.stdout)
P

# Il registro resta riservato; il resto dell'installazione usa i permessi normali, altrimenti
# l'utente eduwisp non può leggere i propri programmi.
: > "$REGISTRO"
umask 022
if ANSIBLE_ROLES_PATH=$BASE ANSIBLE_NOCOLOR=1 ANSIBLE_PIPELINING=1 ansible-playbook -i localhost, -c local \
    -e ansible_python_interpreter=/usr/bin/python3 -e "@$VARS" "$BASE/first-boot/family.yml" 2>&1 | tee "$REGISTRO" | grep --line-buffered '^TASK'; then
  find "$R" -type f -exec shred -u {} +
  rmdir "$R"
  touch "$STATO/fatto"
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
  cat > /etc/issue <<F

EduWISP Family (beta)   https://$SITO   IP $IP
Solo dati di esempio. Certificato autofirmato: il browser avvisa e le app non si collegano.
Codice dei dati: /root/EDUWISP-CODICI.txt (copialo fuori dal server)
Apertura dei dati all'avvio: $SBLOCCO
Pannello di gestione: https://$IP:9443  (utente admin, la password di root scelta nell'installatore)
Impronta del pannello (SHA-256): $PANNELLO

F
  cat /etc/issue
  systemctl is-active eduwisp nginx postgresql | tr '\n' ' '
else
  echo "Installazione non riuscita. Registro: $REGISTRO. Al prossimo avvio si riprova."
  exit 1
fi
