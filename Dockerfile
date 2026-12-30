# Loyd's MCP server as a container (2026-12-12), for boxes that run everything in
# Docker (Unraid). It acts on the host over SSH (LOYD_REMOTE), exactly as the
# tokyo7 Loyd on panel does: the container itself holds no host access at all.
# Compose file and setup: deploy/box/ (one box, acting on its host) and
# deploy/standalone/ (a Loyd of his own: own memory, own local model, 2026-12-22).
# Multi-arch base (amd64 and arm64); holds no keys: tokens come from the env at run time.
FROM python:3.12-slim

# procps: `free` and `uptime` for the ops kit when Loyd checks his own container (2026-12-22)
# The rest is for the netdiag kit's checks (2026-12-26): ping, traceroute, dig, curl, openssl, ip.
# util-linux: setpriv, so read-only callers' commands run as nobody (secretguard.py, 2026-12-30).
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-client procps \
      iputils-ping traceroute bind9-dnsutils curl openssl iproute2 util-linux \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/loyd
COPY requirements-mcp.txt .
RUN pip install --no-cache-dir -r requirements-mcp.txt
COPY *.py hihi_rules.md ./
COPY gui ./gui
COPY kits ./kits
COPY kb ./kb
COPY profiles ./profiles
# `docker compose exec loyd loyd` opens the terminal chat
RUN printf '#!/bin/sh\nexec python /opt/loyd/cli.py "$@"\n' > /usr/local/bin/loyd && chmod 755 /usr/local/bin/loyd

# Audit log and state (~/.loyd) live on a volume; SSH config and key are mounted read-only.
ENV HOME=/root LOYD_MCP_HOST=0.0.0.0 LOYD_MCP_PORT=8848 PYTHONUNBUFFERED=1
EXPOSE 8848
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8848/healthz',timeout=4)"
CMD ["python", "loyd_mcp.py"]
