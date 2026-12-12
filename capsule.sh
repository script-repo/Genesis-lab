#!/usr/bin/env bash
# Host-side companion for the Compose installation. No private keys enter the containers.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
case "${1:-}" in
  memory|memory-set|memory-benchmark|report|trial|export|import|replay|bind) ;;
  *) echo 'Usage: ./capsule.sh memory|memory-set|memory-benchmark|trial|report|export|import|replay|bind --help' >&2; exit 2 ;;
esac
tools=(uv)
if [[ $1 == export || $1 == import ]]; then tools+=(minisign age zstd); fi
for tool in "${tools[@]}"; do
  command -v "$tool" >/dev/null || { echo "Missing host tool: $tool" >&2; exit 2; }
done
password=$(sed -n 's/^GENESIS_PASSWORD=//p' .env)
database=$(sed -n 's/^GENESIS_DATABASE=//p' .env)
database=${database:-genesis}
if [[ ! $password =~ ^[A-Za-z0-9_-]+$ || ! $database =~ ^[A-Za-z0-9_]+$ ]]; then
  echo 'Check the Compose database configuration in .env' >&2
  exit 2
fi
export GENESIS_DB_URL="postgresql+psycopg://genesis:$password@127.0.0.1:55432/$database"
exec uv run --frozen genesis --config /dev/null "$@"
