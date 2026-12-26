#!/usr/bin/env bash
# Which graphics card Loyd's model can use on this Linux box, and the compose files for it.
#   ./gpu.sh kind    nvidia | amd | vulkan | cpu
#   ./gpu.sh name    the card's name, or nothing
#   ./gpu.sh files   the COMPOSE_FILE value for that kind (empty for cpu)
# LOYD_GPU=nvidia|amd|vulkan|cpu in the environment overrides the guess (.env only records it).
# GPU_DOCKER is the docker command to ask (the Hi Hi app passes "sudo docker" when it must).
set -u

docker_cmd() { ${GPU_DOCKER:-docker} "$@"; }

# The display cards, one per line: "<vendor id> <name>". lspci gives names; /sys gives ids.
cards() {
  if command -v lspci >/dev/null 2>&1; then
    lspci -nn 2>/dev/null | grep -Ei 'vga|3d controller|display controller' |
      sed -nE 's/^[^ ]+ [^:]+: (.*) \[([0-9a-f]{4}):[0-9a-f]{4}\].*$/\2 \1/p'
  else
    local d v
    for d in /sys/class/drm/card[0-9]*/device; do
      [ -r "$d/vendor" ] || continue
      v="$(cat "$d/vendor")"; echo "${v#0x} card"
    done | sort -u
  fi
}

override() {
  case "${LOYD_GPU:-}" in nvidia|amd|vulkan|cpu) echo "$LOYD_GPU" ;; esac
}

kind() {
  local o; o="$(override)"; [ -n "$o" ] && { echo "$o"; return; }
  # NVIDIA: only when Docker has NVIDIA's runtime (the container toolkit).
  if grep -q nvidia <<<"$(docker_cmd info --format '{{json .Runtimes}}' 2>/dev/null)"; then echo nvidia; return; fi
  [ -e "${GPU_DEV:-/dev}/dri" ] || { echo cpu; return; }
  local c; c="$(cards)"
  # AMD (vendor 1002): ROCm when AMD's compute driver is there (/dev/kfd), else Vulkan,
  # which works with the driver Linux already ships.
  if grep -q '^1002 ' <<<"$c"; then
    [ -e "${GPU_DEV:-/dev}/kfd" ] && echo amd || echo vulkan; return
  fi
  # Intel (8086): only Arc cards. The graphics built into most Intel CPUs is no faster than the CPU.
  if grep -Ei '^8086 ' <<<"$c" | grep -qEi 'arc|alchemist|battlemage|dg2'; then echo vulkan; return; fi
  echo cpu
}

name() {
  local k="${1:-$(kind)}" c
  if [ "$k" = nvidia ] && command -v nvidia-smi >/dev/null 2>&1; then
    nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1; return
  fi
  c="$(cards)"
  case "$k" in
    amd)    grep '^1002 ' <<<"$c" | head -1 | short ;;
    vulkan) { grep '^1002 ' <<<"$c"; grep -Ei '^8086 ' <<<"$c" | grep -Ei 'arc|alchemist|battlemage|dg2'; } | head -1 | short ;;
  esac
}

# "1002 Advanced Micro Devices, Inc. [AMD/ATI] Navi 31 [Radeon RX 7900 XTX]" -> "AMD Radeon RX 7900 XTX"
short() {
  local id n m; read -r id n || return 0
  m="$(sed -nE 's/.*\[([^]]+)\]$/\1/p' <<<"$n")"
  case "$id" in 1002) id=AMD ;; 8086) id=Intel ;; *) id="" ;; esac
  case "$m" in "") echo "${id:+$id }$n" ;; AMD*|Intel*) echo "$m" ;; *) echo "${id:+$id }$m" ;; esac
}

# NVIDIA's cards by CDI name, when Docker lists them. A container that gets the card this way
# keeps it when systemd reloads (an Ubuntu update does that); one that gets it from the older
# runtime hook can lose it and quietly fall back to the CPU (Binsky-Box, 2026-12-25).
cdi() { grep -q 'nvidia\.com/gpu=all' <<<"$(docker_cmd info --format '{{json .DiscoveredDevices}}' 2>/dev/null)"; }

files() {
  case "${1:-$(kind)}" in
    nvidia) if cdi; then echo "docker-compose.yml:compose.cdi.yml"; else echo "docker-compose.yml:compose.gpu.yml"; fi ;;
    amd)    echo "docker-compose.yml:compose.amd.yml" ;;
    vulkan) echo "docker-compose.yml:compose.vulkan.yml" ;;
    *)      echo "" ;;
  esac
}

case "${1:-kind}" in
  kind)  kind ;;
  name)  name "${2:-}" ;;
  files) files "${2:-}" ;;
  *) echo "usage: $0 kind|name|files" >&2; exit 2 ;;
esac
