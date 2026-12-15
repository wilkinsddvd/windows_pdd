#!/bin/sh
set -eu
if [ "$(id -u)" != 0 ]; then
  echo 'Run with sudo on the target Linux server.' >&2
  exit 1
fi
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
command -v systemctl >/dev/null
command -v openssl >/dev/null
command -v curl >/dev/null
/usr/bin/python3 -c 'import sys; assert sys.version_info >= (3, 9)'
install -d -m 0755 /opt/pdd-positive-api
install -m 0644 "$here/app.py" /opt/pdd-positive-api/app.py
if [ ! -e /etc/pdd-positive-api.env ]; then
  ( umask 077; printf 'PDD_API_TOKEN=%s\n' "$(openssl rand -hex 32)" > /etc/pdd-positive-api.env )
fi
install -m 0644 "$here/pdd-positive-api.service" /etc/systemd/system/pdd-positive-api.service
systemctl daemon-reload
systemctl enable pdd-positive-api.service
systemctl restart pdd-positive-api.service
curl --fail --silent --show-error --retry 4 --retry-connrefused http://172.21.0.1:8787/health
printf '\n'
