#!/usr/bin/env bash
# One command to a working Loyd: ./up.sh
# Makes .env with a fresh token (first run only), uses an NVIDIA, AMD or Intel Arc card if
# Docker can reach one (./gpu.sh decides; LOYD_GPU=cpu|nvidia|amd|vulkan overrides),
# builds and starts Loyd and his local model, then checks he answers.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

say()  { printf '\033[36m▸ %s\033[0m\n' "$*"; }
warn() { printf '\033[33m! %s\033[0m\n' "$*"; }
die()  { printf '\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || die "Docker is needed: https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is needed (the 'docker compose' plugin)."

if [ ! -f .env ]; then
  token="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  [ "${#token}" -eq 48 ] || die "could not make a token"
  umask 077
  sed "s/^LOYD_MCP_TOKENS=owner:o:CHANGE_ME$/LOYD_MCP_TOKENS=owner:o:${token}/" env.example > .env
  unset token
  kind="$(./gpu.sh kind)"; card="$(./gpu.sh name "$kind")"
  echo "LOYD_GPU=$kind" >> .env
  [ -n "$card" ] && echo "LOYD_GPU_NAME=$card" >> .env
  files="$(./gpu.sh files "$kind")"
  [ -n "$files" ] && echo "COMPOSE_FILE=$files" >> .env
  case "$kind" in
    nvidia) say "NVIDIA card found${card:+ ($card)}: the model will run on it." ;;
    amd)    say "AMD card found${card:+ ($card)}: the model runs on it through AMD's ROCm driver." ;;
    vulkan) say "Graphics card found${card:+ ($card)}: the model runs on it through Vulkan." ;;
    *)      say "No graphics card that Docker can use: the model runs on the CPU (slower, same answers)." ;;
  esac
  say "Made .env with your own token. See it with:  grep LOYD_MCP_TOKENS $(pwd)/.env"
fi
grep -q 'owner:o:CHANGE_ME' .env && die ".env still has CHANGE_ME as the token: put one in (openssl rand -hex 24)."
mkdir -p data/notes models ssh

say "Building and starting (the first start downloads the model, a few GB)…"
docker compose up -d --build

port="$(sed -n 's/^LOYD_PORT=//p' .env | tail -1)"; port="${port:-8848}"
for _ in $(seq 1 30); do
  if docker compose exec -T loyd python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8848/healthz',timeout=3)" </dev/null >/dev/null 2>&1; then
    printf '\033[32m✓ Loyd is up.\033[0m\n'
    cat <<MSG

  Chat in the terminal:   docker compose exec loyd loyd
  Model download:         docker compose logs -f model-pull   (chat works once it ends)
  MCP address:            http://127.0.0.1:${port}/mcp/   with the token from .env as a Bearer token
  His memory:             $(pwd)/data/brain.db (a sample project is in it)
  Stop:                   docker compose down

MSG
    exit 0
  fi
  sleep 2
done
die "Loyd did not answer on port ${port}. Look at: docker compose logs loyd"
