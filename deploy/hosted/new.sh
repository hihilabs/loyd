#!/usr/bin/env bash
# Make and start one person's private copy, then print their one-time sign-in code.
#   MODEL_URL=http://host.docker.internal:11434 ./new.sh <name> <port>
set -euo pipefail
cd "$(dirname "$0")"
name="${1:-}"; port="${2:-}"
[[ "$name" =~ ^[a-z0-9][a-z0-9-]{0,30}$ && "$port" =~ ^[0-9]{4,5}$ ]] || { echo "usage: ./new.sh <name> <port>" >&2; exit 2; }
dir="people/$name"; env="$dir/env"
if [ ! -f "$env" ]; then
  : "${MODEL_URL:?set MODEL_URL to the shared model server}"
  uid="$(id -u)"; gid="$(id -g)"
  [ "$uid" = 0 ] && { uid=10001; gid=10001; }          # never run a copy as root
  mkdir -p "$dir/data"; chmod 700 "$dir" "$dir/data"
  token="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  ( umask 077
    printf 'COPY_NAME=%s\nCOPY_PORT=%s\nCOPY_UID=%s\nCOPY_GID=%s\nCOPY_TOKENS=%s:o:%s\nMODEL_URL=%s\nMODEL_NAME=%s\nMODEL_API=%s\n' \
      "$name" "$port" "$uid" "$gid" "$name" "$token" "$MODEL_URL" "${MODEL_NAME:-qwen3.5:4b}" "${MODEL_API:-ollama}" > "$env" )
  if [ "$(id -u)" = 0 ]; then chown -R "$uid:$gid" "$dir/data"; fi
fi
docker network inspect hihi-hosted >/dev/null 2>&1 || docker network create --subnet "${HOSTED_SUBNET:-172.30.250.0/24}" \
  -o com.docker.network.bridge.enable_icc=false hihi-hosted >/dev/null
if ! ./firewall.sh check && [ "${HIHI_NO_FIREWALL:-}" != 1 ]; then
  echo "The firewall rule isn't in place, so no copy was started. As root: ./firewall.sh on" >&2
  exit 1
fi
docker compose -p "hihi-$name" --env-file "$env" up -d --build
echo "Sign-in code (once, 10 minutes):"
docker compose -p "hihi-$name" --env-file "$env" exec copy python gui.py code
