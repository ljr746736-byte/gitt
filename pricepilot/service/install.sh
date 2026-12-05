#!/usr/bin/env bash
# Run on the operator's Tokyo Ubuntu server, from the extracted service directory.
set -eu -o pipefail
export LC_ALL=C
umask 022
cd -- "$(dirname -- "$0")"
ip=202.182.104.194
if [[ $(id -u) != 0 ]]; then echo "Run this setup on the server as root."; exit 1; fi
if ! ip -o -4 addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fxq "$ip"; then
  echo "Stopped: this instance does not have the configured Tokyo address $ip."; exit 1
fi
if ss -Hltn 'sport = :8443' | grep -q . && [[ ! -f /etc/nginx/conf.d/pricepilot-managed-8443.conf ]]; then
  echo 'Port 8443 already belongs to another service. Stopped before changing it.'; exit 1
fi
if ! command -v nginx >/dev/null && ss -Hltn 'sport = :80' | grep -q .; then
  echo 'An existing web server uses port 80. Use the existing reverse proxy as described in SERVER.md.'; exit 1
fi
if ! command -v nginx >/dev/null || ! command -v python3 >/dev/null || ! command -v curl >/dev/null; then
  apt-get update && apt-get install -y nginx python3 curl
fi
if ! command -v certbot >/dev/null || ! certbot --help all | grep 'ip-address' >/dev/null; then
  command -v snap >/dev/null || { echo 'Install Certbot 5.4 or newer and run setup again.'; exit 1; }
  snap list certbot >/dev/null 2>&1 || snap install --classic certbot
  cert=/snap/bin/certbot
else cert=$(command -v certbot)
fi
python3 - "$("$cert" --version)" <<'PY'
import re,sys
m=re.search(r'(\d+)\.(\d+)',sys.argv[1])
if not m or tuple(map(int,m.groups()))<(5,4): sys.exit("Certbot 5.4 or newer is required for IP certificates with webroot.")
PY
systemctl start nginx
if [[ ! -s /etc/letsencrypt/live/$ip/fullchain.pem ]]; then
  read -r -p 'Existing HTTP webroot for this IP [/var/www/html]: ' webroot
  webroot=${webroot:-/var/www/html}
  [[ -d $webroot ]] || { echo 'Webroot missing.'; exit 1; }
  "$cert" certonly --cert-name "$ip" --webroot --webroot-path "$webroot" --preferred-profile shortlived --ip-address "$ip"
fi
install -d -m 755 /opt/pricepilot-managed /opt/pricepilot-managed/service /opt/pricepilot-managed/backend
install -m 644 gateway.py verify_live.py /opt/pricepilot-managed/service/
cp -R ../backend/. /opt/pricepilot-managed/backend/
chmod -R a+rX /opt/pricepilot-managed/backend
install -d -m 700 /etc/pricepilot-managed
python3 - <<'PY'
from pathlib import Path
from getpass import getpass
import os,tempfile
folder=Path('/etc/pricepilot-managed')
for name,label in [('OPENAI_API_KEY','new OpenAI project key'),('SMZDM_API_KEY','Haina API key')]:
    target=folder/name
    suffix=' (Enter keeps existing)' if target.is_file() else ''
    value=getpass(label+suffix+': ').strip()
    if not value and target.is_file(): continue
    if not value or len(value)>1024 or not value.isascii() or any(c.isspace() or not c.isprintable() for c in value):
        raise SystemExit('Missing or invalid credential; rerun setup.')
    fd,tmp=tempfile.mkstemp(dir=folder)
    with os.fdopen(fd,'w') as f: f.write(value)
    os.replace(tmp,target)
PY
install -m 644 pricepilot-managed.service /etc/systemd/system/pricepilot-managed.service
install -m 644 nginx-8443.conf /etc/nginx/conf.d/pricepilot-managed-8443.conf
nginx -t
systemctl daemon-reload
systemctl enable pricepilot-managed.service
systemctl restart pricepilot-managed.service
systemctl reload nginx
install -d -m 755 /etc/letsencrypt/renewal-hooks/deploy
printf '%s\n' '#!/bin/sh' 'systemctl reload nginx' > /etc/letsencrypt/renewal-hooks/deploy/pricepilot-nginx
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/pricepilot-nginx
if systemctl cat certbot.timer >/dev/null 2>&1; then systemctl enable --now certbot.timer; fi
for attempt in 1 2 3 4 5; do
  if curl -fsS --max-time 5 "https://$ip:8443/pricing/v1/health"; then
    echo; echo 'HTTPS health OK. The next step verifies a real model call and Haina lookup.'; exit 0
  fi
  sleep 1
done
echo 'Service installed but HTTPS health check failed. Check systemctl status pricepilot-managed and inbound TCP 8443.'; exit 1
