# Loyd's MCP server as a container (2026-12-12), for boxes that run everything in
# Docker (Unraid). It acts on the host over SSH (LOYD_REMOTE), exactly as the
# tokyo7 Loyd on panel does: the container itself holds no host access at all.
# Compose file and setup: deploy/box/.
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-client \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/loyd
COPY requirements-mcp.txt .
RUN pip install --no-cache-dir -r requirements-mcp.txt
COPY *.py ./
COPY kits ./kits
COPY kb ./kb

# Audit log and state (~/.loyd) live on a volume; SSH config and key are mounted read-only.
ENV HOME=/root LOYD_MCP_HOST=0.0.0.0 LOYD_MCP_PORT=8848 PYTHONUNBUFFERED=1
EXPOSE 8848
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8848/healthz',timeout=4)"
CMD ["python", "loyd_mcp.py"]
