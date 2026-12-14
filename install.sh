#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
[[ $(uname -s) == Linux ]] || { echo 'Requires Linux host networking'; exit 1; }
docker compose version
docker info >/dev/null
if [[ ! -e .env ]]; then
  secret=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
  printf 'GENESIS_PASSWORD=%s\n' "$secret" > .env
fi
if ! grep -Eq '^GENESIS_PASSWORD=[a-zA-Z0-9_-]+$' .env; then
  echo 'Set GENESIS_PASSWORD in .env using URL-safe letters, digits, underscores and dashes.'
  exit 1
fi
if [[ -n ${GENESIS_PASSWORD:-} || -n ${GENESIS_DATABASE:-} ]]; then
  echo 'Unset shell GENESIS_PASSWORD and GENESIS_DATABASE first. Compose uses .env.'
  exit 1
fi
opts=()
if [[ -f /etc/ssl/certs/ca-certificates.crt ]]; then
  opts+=(--secret id=ca,src=/etc/ssl/certs/ca-certificates.crt)
fi
docker build "${opts[@]}" -t genesis-lab:0.11.0 .
docker compose up --no-build -d --wait
echo 'Genesis Lab ready at http://127.0.0.1:8080'
