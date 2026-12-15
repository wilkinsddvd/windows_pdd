#!/bin/sh
# Run from a local terminal; OpenSSH may prompt for the server password.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
target=${1:-root@211.101.247.7}
tmp=$(mktemp "${TMPDIR:-/tmp}/pdd-deploy.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
tar -C "$here" -czf "$tmp" app.py pdd-positive-api.service install.sh
ssh -o StrictHostKeyChecking=yes "$target" '
  set -eu
  stage=$(mktemp -d)
  trap '\''rm -rf "$stage"'\'' EXIT HUP INT TERM
  tar -xzf - -C "$stage"
  if [ "$(id -u)" = 0 ]; then
    sh "$stage/install.sh"
  else
    sudo -n sh "$stage/install.sh"
  fi
' < "$tmp"
