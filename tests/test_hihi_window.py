"""deploy/desktop/hihi-window with stand-ins for docker, tailscale and the browser."""
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "deploy", "desktop", "hihi-window")

DOCKER = r"""#!/bin/sh
echo "ctx=${DOCKER_CONTEXT:-} $*" >> "$LOG"
case "$*" in
  "context inspect"*) echo "${FAKE_HOST:-unix:///var/run/docker.sock}" ;;
  "compose config --services") printf 'loyd\n'; [ -n "${OLD:-}" ] || echo gui ;;
  "compose ps --status running --services") echo loyd; echo gui ;;
  *"gui.py code") echo ABCDE-FGHJK ;;
  *"gui.py phone") echo THE-QR ;;
esac
"""
TAILSCALE = r"""#!/bin/sh
echo "tailscale $*" >> "$LOG"
case "$*" in
  "status --json") printf '{\n  "Version": "1",\n  "Self": {\n    "DNSName": "box.tail1.ts.net.",\n  },\n  "Peer": {\n    "DNSName": "other.tail1.ts.net."\n  }\n}\n' ;;
  "serve status") echo "|-- / proxy http://127.0.0.1:$PORT_NOW" ;;
esac
"""


@pytest.fixture
def box(tmp_path):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    stack, bins, log = tmp_path / "hihi/loyd/deploy/standalone", tmp_path / "bin", tmp_path / "log"
    stack.mkdir(parents=True)
    bins.mkdir()
    log.touch()
    (stack / ".env").write_text(f"LOYD_GUI_PORT={srv.server_port}\n")
    for name, text in {"docker": DOCKER, "tailscale": TAILSCALE,
                       "google-chrome": '#!/bin/sh\necho "chrome $*" >> "$LOG"\n'}.items():
        (bins / name).write_text(text)
        (bins / name).chmod(0o755)

    def run(*args, **env):
        p = subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                           env={"PATH": f"{bins}:/usr/bin:/bin", "HOME": str(tmp_path), "HIHI_HOME": str(tmp_path / "hihi"),
                                "LOG": str(log), "PORT_NOW": str(srv.server_port), **env})
        return p, log
    run.port, run.stack = srv.server_port, stack
    yield run
    srv.shutdown()


def wait_for(log, text):
    for _ in range(100):
        if text in log.read_text():
            return True
        threading.Event().wait(0.02)
    return False


def test_it_opens_a_signed_in_window(box):
    p, log = box()
    assert p.returncode == 0, p.stderr
    assert wait_for(log, f"chrome --app=http://127.0.0.1:{box.port}/#c=ABCDE-FGHJK")


def test_it_uses_this_machines_docker(box):
    _p, log = box("code", FAKE_HOST="ssh://root@tokyo7")
    lines = [x for x in log.read_text().splitlines() if "compose" in x]
    assert lines and all(x.startswith("ctx=default ") for x in lines)


def test_phone_saves_this_computers_own_address(box):
    p, log = box("phone")
    assert p.returncode == 0 and "THE-QR" in p.stdout, p.stderr
    assert "gui.py url https://box.tail1.ts.net:8849" in log.read_text()


def test_it_says_what_to_do_when_loyd_is_missing_or_old(box):
    assert "pick 4 (Update)" in box(OLD="1")[0].stderr
    (box.stack / ".env").unlink()
    p, _ = box()
    assert p.returncode == 1 and "Click Hi Hi first" in p.stderr
