#!/usr/bin/env bash
# Keep hosted copies off this host and the home network (as root).
#   ./firewall.sh on [model-ip] [model-port]   default: this host, as containers see it, 11434
#   ./firewall.sh check | off
# A copy may reach the model server and the public internet, nothing private. The rules
# live until a reboot: run `on` again after one.
set -euo pipefail
net="${HOSTED_SUBNET:-172.30.250.0/24}"
ipt() { iptables -w "$@"; }
hooked() { ipt -C DOCKER-USER -s "$net" -j HIHI-FWD 2>/dev/null && ipt -C INPUT -s "$net" -j HIHI-IN 2>/dev/null; }
off() {
  ipt -D DOCKER-USER -s "$net" -j HIHI-FWD 2>/dev/null || true
  ipt -D INPUT -s "$net" -j HIHI-IN 2>/dev/null || true
  for c in HIHI-FWD HIHI-IN; do ipt -F "$c" 2>/dev/null || true; ipt -X "$c" 2>/dev/null || true; done
}
case "${1:-}" in
  check) hooked ;;
  off) off ;;
  on)
    ip="${2:-$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')}"
    port="${3:-11434}"
    [[ "$ip" =~ ^[0-9.]+$ && "$port" =~ ^[0-9]+$ ]] || { echo "usage: ./firewall.sh on [model-ip] [model-port]" >&2; exit 2; }
    off
    for c in HIHI-FWD HIHI-IN; do
      ipt -N "$c"
      ipt -A "$c" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
      # The address as the copy asked for it, so a model published by another container counts too.
      ipt -A "$c" -p tcp -m conntrack --ctorigdst "$ip" --ctorigdstport "$port" -j RETURN
    done
    for private in 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16 224.0.0.0/4; do
      ipt -A HIHI-FWD -d "$private" -j DROP
    done
    ipt -A HIHI-IN -j DROP                       # nothing else on this host, at any address
    ipt -I DOCKER-USER -s "$net" -j HIHI-FWD
    ipt -I INPUT -s "$net" -j HIHI-IN
    echo "Hosted copies ($net) can reach $ip:$port and the public internet only." ;;
  *) echo "usage: ./firewall.sh on [model-ip] [model-port] | check | off" >&2; exit 2 ;;
esac
