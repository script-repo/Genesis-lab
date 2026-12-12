#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
unset GENESIS_PASSWORD GENESIS_DATABASE
db=$(sed -n 's/^GENESIS_DATABASE=//p' .env)
db=${db:-genesis}
pg() { docker compose exec -T postgres "$@"; }
case "${1:-}" in
  backup)
    mkdir -p backups
    dest=$(mktemp backups/lab-XXXXXXXX.dump)
    pg pg_dump -Fc -U genesis "$db" > "$dest"
    pg pg_restore --list < "$dest" >/dev/null
    sha256sum "$dest" > "$dest.sha256"
    echo "$dest"
    ;;
  restore)
    file=${2:?Specify backups/NAME.dump}
    [[ $(sha256sum "$file" | cut -d' ' -f1) == $(cut -d' ' -f1 "$file.sha256") ]]
    target=restore_$(date +%s)
    pg createdb -U genesis "$target"
    pg pg_restore -U genesis --no-owner --single-transaction -d "$target" < "$file"
    pg psql -v ON_ERROR_STOP=1 -U genesis -d "$target" -c "UPDATE missions SET status='paused',inflight=NULL WHERE status IN ('running','queued','blocked')"
    docker compose stop worker web
    sed '/^GENESIS_DATABASE=/d' .env > .env.new
    printf '\nGENESIS_DATABASE=%s\n' "$target" >> .env.new
    mv .env.new .env
    echo "Previous database retained as $db. Selected $target."
    docker compose up --no-build -d --wait
    ;;
  *) echo "Use ./lab.sh backup or ./lab.sh restore backups/NAME.dump"; exit 2;;
esac
