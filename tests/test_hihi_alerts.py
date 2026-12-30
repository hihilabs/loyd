"""deploy/desktop/hihi-alerts against a stand-in Hi Hi, notify-send, xdg-open and systemctl."""
import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "deploy", "desktop", "hihi-alerts")

NOTIFY = r"""#!/bin/sh
case "$*" in --help) echo "  -A, --action=NAME=Text" ; exit 0 ;; esac
echo "notify $*" >> "$LOG"
[ -z "${PRESS:-}" ] || echo "$PRESS"
"""


@pytest.fixture
def hihi(tmp_path, monkeypatch):
    state = {"alerts": [], "asked": [], "acts": [], "code": 200}

    class H(BaseHTTPRequestHandler):
        def reply(self, code, body):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            state["asked"].append((self.path, self.headers.get("Authorization")))
            self.reply(state["code"], {"alerts": state["alerts"]})

        def do_POST(self):
            state["acts"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.reply(200, {"ok": True})

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    bins, log = tmp_path / "bin", tmp_path / "log"
    bins.mkdir()
    log.touch()
    for name, text in {"notify-send": NOTIFY, "xdg-open": '#!/bin/sh\necho "open $*" >> "$LOG"\n',
                       "systemctl": '#!/bin/sh\necho "systemctl $*" >> "$LOG"\n'}.items():
        (bins / name).write_text(text)
        (bins / name).chmod(0o755)
    server = f"http://127.0.0.1:{srv.server_port}"
    for k, v in {"PATH": f"{bins}:/usr/bin:/bin", "LOG": str(log), "XDG_CONFIG_HOME": str(tmp_path / "config"),
                 "XDG_STATE_HOME": str(tmp_path / "state"), "HIHI_SERVER": server}.items():
        monkeypatch.setenv(k, v)
    loader = importlib.machinery.SourceFileLoader("hihi_alerts", SCRIPT)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("hihi_alerts", loader))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)            # deploy/desktop holds files only
    loader.exec_module(mod)
    yield mod, state, log, {"server": server, "key": "hihid_abc"}
    srv.shutdown()


ALERT = {"id": 7, "title": "Dentist", "body": "In 10 min <b>", "link": "/calendar/", "act": "signed"}


def test_shows_each_once_and_says_what_it_has(hihi):
    mod, state, log, cfg = hihi
    state["alerts"] = [ALERT]
    after = mod.once(cfg, 0, False)
    assert after == 7 and mod.once(cfg, after, False) == 7
    time.sleep(0.3)
    assert log.read_text().count("notify ") == 1
    assert "Dentist In 10 min &lt;b&gt;" in log.read_text()
    assert [p for p, _ in state["asked"]] == ["/device/api/desktop?after=0", "/device/api/desktop?after=7"]
    assert state["asked"][0][1] == "Bearer hihid_abc"


def test_buttons(hihi, monkeypatch):
    mod, state, log, cfg = hihi
    monkeypatch.setenv("PRESS", "snooze")
    mod.show(cfg, ALERT, True)
    assert state["acts"] == [{"token": "signed", "action": "snooze"}]
    monkeypatch.setenv("PRESS", "open")
    mod.show(cfg, ALERT, True)
    time.sleep(0.3)
    assert f"open {cfg['server']}/calendar/" in log.read_text()


def test_only_hihi_pages_are_opened(hihi):
    mod, _, _, cfg = hihi
    for link in ("https://elsewhere.test/x", "//elsewhere.test/x", "file:///etc/passwd"):
        assert mod.link_of(cfg, link) == cfg["server"] + "/dashboard/"


def test_the_key_only_goes_over_https(hihi):
    mod = hihi[0]
    assert mod.server_ok("https://hihilabs.xyz") and not mod.server_ok("http://hihilabs.xyz")


def test_setup_saves_privately_and_starts_the_service_then_off(hihi, monkeypatch):
    mod, _, log, cfg = hihi
    monkeypatch.setattr(mod.getpass, "getpass", lambda _p: "hihid_abc")
    assert mod.setup() == 0
    assert stat.S_IMODE(os.stat(mod.CONFIG).st_mode) == 0o600 and mod.load() == cfg
    assert "RestartPreventExitStatus=3 4" in open(mod.UNIT_FILE).read()
    assert "systemctl --user restart hihi-alerts.service" in log.read_text()
    assert mod.off() == 0 and mod.load() is None and not os.path.exists(mod.UNIT_FILE)


def test_a_wrong_key_saves_nothing(hihi, monkeypatch):
    mod, state, _, _ = hihi
    state["code"] = 401
    monkeypatch.setattr(mod.getpass, "getpass", lambda _p: "hihid_nope")
    assert mod.setup() == 1 and not os.path.exists(mod.CONFIG)


def test_a_removed_computer_stops_and_says_so(hihi, monkeypatch):
    mod, state, log, cfg = hihi
    os.makedirs(os.path.dirname(mod.CONFIG))
    with open(mod.CONFIG, "w") as f:
        json.dump(cfg, f)
    state["code"] = 401
    assert mod.run() == mod.REFUSED
    assert "Reminders are off" in log.read_text()
