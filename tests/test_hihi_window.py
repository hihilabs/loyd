"""deploy/desktop/hihi-window with stand-ins for docker, tailscale and the browser."""
import json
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

    def run(*args, script=SCRIPT, **env):
        p = subprocess.run(["bash", script, *args], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                           env={"PATH": f"{bins}:/usr/bin:/bin", "HOME": str(tmp_path), "HIHI_HOME": str(tmp_path / "hihi"), "HIHI_BROWSER": "1",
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


SYSTEMCTL = r"""#!/bin/sh
echo "systemctl $*" >> "$LOG"
"""


def test_the_helpers_stay_as_user_services(box, tmp_path):
    """Opening the window once leaves the helpers as user services, so the room's terminal and your
    code folders are still there after the computer restarts, with the window shut."""
    desk = box.stack.parent / "desktop"
    desk.mkdir()
    for name in ("hihi-helpers", "loyd-work"):
        (desk / name).write_text("import sys\nsys.exit(0)\n")
    (tmp_path / "bin" / "systemctl").write_text(SYSTEMCTL)
    (tmp_path / "bin" / "systemctl").chmod(0o755)
    p, log = box(SHELL="/bin/zsh", PATH=f"{tmp_path}/bin:/usr/bin:/bin:/odd%path")
    assert p.returncode == 0, p.stderr
    units = tmp_path / ".config/systemd/user"
    for name in ("hihi-helpers", "loyd-work"):
        unit = (units / f"{name}.service").read_text()
        assert f'ExecStart=/usr/bin/python3 "{desk / name}"' in unit and "Restart=on-failure" in unit
        assert f'"HIHI_HOME={tmp_path}/hihi"' in unit and '"SHELL=/bin/zsh"' in unit and "/odd%%path" in unit
        assert "WantedBy=default.target" in unit
        assert f"systemctl --user enable --now {name}.service" in log.read_text()
    assert log.read_text().count("daemon-reload") == 2
    p, log = box(SHELL="/bin/zsh", PATH=f"{tmp_path}/bin:/usr/bin:/bin:/odd%path")       # nothing changed: no reload
    assert p.returncode == 0 and log.read_text().count("daemon-reload") == 2


def with_app(box, tmp_path, check):
    """hihi-window beside a stand-in for the desktop app."""
    d = tmp_path / "installed"
    d.mkdir()
    with open(SCRIPT) as f:
        (d / "hihi-window").write_text(f.read())
    (d / "hihi-app").write_text(f'#!/bin/sh\n[ "$1" = --check ] && exit {check}\necho "app args=[$*] url=$HIHI_URL" >> "$LOG"\n')
    (d / "hihi-app").chmod(0o755)
    return box(HIHI_BROWSER="", script=str(d / "hihi-window"))


def test_it_opens_as_its_own_app_and_keeps_the_code_off_the_command_line(box, tmp_path):
    p, log = with_app(box, tmp_path, check=0)
    assert p.returncode == 0, p.stderr
    assert wait_for(log, f"app args=[] url=http://127.0.0.1:{box.port}/#c=ABCDE-FGHJK")
    assert "chrome" not in log.read_text()


def test_it_uses_the_browser_when_the_app_cannot_run_here(box, tmp_path):
    p, log = with_app(box, tmp_path, check=3)
    assert "gir1.2-webkit2-4.1" in p.stdout
    assert wait_for(log, "chrome --app=")


def test_the_app_only_takes_an_address_on_this_computer():
    app = os.path.join(ROOT, "deploy", "desktop", "hihi-app")
    if subprocess.run([app, "--check"], capture_output=True).returncode == 3:
        pytest.skip("WebKitGTK isn't installed here")
    for url in ("", "https://127.0.0.1/", "http://127.0.0.1.example.com/", "file:///etc/passwd"):
        p = subprocess.run([app], capture_output=True, text=True, timeout=20, env={**os.environ, "HIHI_URL": url})
        assert p.returncode == 2 and "hihi-window" in p.stderr, url


def test_the_music_bar_follows_and_drives_the_player(tmp_path):
    app = os.path.join(ROOT, "deploy", "desktop", "hihi-app")
    # The system's Python, or an older one beside it where that has the GTK bindings.
    py = next((x for x in ("/usr/bin/python3", "/usr/bin/python3.12") if os.path.exists(x)
               and subprocess.run([x, app, "--check"], capture_output=True).returncode != 3), None)
    if not py or not os.path.exists("/usr/bin/dbus-run-session"):
        pytest.skip("needs a session bus and WebKitGTK")
    p = subprocess.run(["dbus-run-session", "--", py, os.path.join(ROOT, "tests", "fixtures", "media_check.py")],
                       capture_output=True, text=True, timeout=60, env={**os.environ, "HOME": str(tmp_path)})
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["nothing"] is None and got["idle_tab"] is None
    assert got["paused"]["title"] == "Old song" and not got["paused"]["playing"]
    now = got["playing"]
    assert (now["title"], now["artist"], now["app"], now["playing"]) == ("New song", "Some Artist", "iChunez", True)
    assert (now["length"], now["position"], now["prev"], now["next"]) == (245, 65, False, True)
    assert got["after_pause"]["app"] == "iChunez" and not got["after_pause"]["playing"]
    assert got["gone"]["title"] == "Old song"
    assert got["presses"] == {"ichunez": ["Next", "Seek 35000000", "PlayPause"], "aaa": ["SetPosition /t/1 30000000", "Previous"]}
    assert got["clock"] == ["0:05", "1:05", "1:02:05"]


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
    assert p.returncode == 1 and "Click Loyd first" in p.stderr


def menu_window(box, *args):
    """Run the menu's own window() from deploy/desktop/hihi, without opening the menu."""
    home = box.stack.parents[2]
    code = (f'source <(sed \'/^main "\\$@"$/d\' "{ROOT}/deploy/desktop/hihi"); window {" ".join(args)}')
    return subprocess.run(["bash", "-c", code], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                          env={"PATH": f"{home.parent}/bin:/usr/bin:/bin", "HOME": str(home.parent), "HIHI_HOME": str(home), "HIHI_BROWSER": "1",
                               "LOG": str(home.parent / "log"), "PORT_NOW": str(box.port)})


def test_the_menu_opens_the_window_too(box):
    log = box.stack.parents[3] / "log"
    assert "pick 4 (update) first" in menu_window(box).stdout.lower()       # an older Loyd without it
    desk = box.stack.parent / "desktop"
    desk.mkdir()
    with open(SCRIPT) as f:
        (desk / "hihi-window").write_text(f.read())
    p = menu_window(box)
    assert "The window is opening." in p.stdout, p.stdout + p.stderr
    assert wait_for(log, "chrome --app=")
    assert "THE-QR" in menu_window(box, "phone").stdout


def test_every_menu_pick_is_shown():
    with open(os.path.join(ROOT, "deploy", "desktop", "hihi")) as f:
        body = f.read().split("\nmenu() {")[1]
    for key in ("w", "p", *"12345678", "q"):
        assert f"$(c 1 {key})" in body, key


def test_install_puts_both_apps_and_their_own_icons_in_place(tmp_path):
    subprocess.run(["bash", os.path.join(ROOT, "deploy", "desktop", "install.sh")], check=True, capture_output=True,
                   env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    share = tmp_path / ".local/share"
    for app in ("hihi", "hihi-window"):
        entry = (share / f"applications/{app}.desktop").read_text()
        assert f"Exec={tmp_path}/.local/bin/{app}\n" in entry and f"Icon={app}\n" in entry
        assert (share / f"icons/hicolor/scalable/apps/{app}.svg").is_file()
        assert os.access(tmp_path / f".local/bin/{app}", os.X_OK)
    assert os.access(tmp_path / ".local/bin/hihi-app", os.X_OK)


def test_the_schedule_tab_goes_only_where_it_was_pointed():
    app = os.path.join(ROOT, "deploy", "desktop", "hihi-app")
    py = next((x for x in ("/usr/bin/python3", "/usr/bin/python3.12") if os.path.exists(x)
               and subprocess.run([x, app, "--check"], capture_output=True).returncode != 3), None)
    if not py:
        pytest.skip("WebKitGTK isn't installed here")
    p = subprocess.run([py, "-I", os.path.join(ROOT, "tests", "fixtures", "schedule_check.py")],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    picks = got["picks"]
    assert picks["hihi"] == ["https://hihilabs.xyz/dash/", []]          # Hi Hi's glance, on Hi Hi's sign-in
    assert picks["hihi-week"] == ["https://hihilabs.xyz/calendar/", []]
    assert picks["google"][0].startswith("https://calendar.google.com/") and picks["google"][1] == ["google.com"]
    assert "microsoftonline.com" in picks["outlook"][1] and picks["proton"][1] == ["proton.me"]
    assert picks["other"] == ["https://cal.fastmail.com/me", ["fastmail.com"]]
    assert picks["nope"] is None and picks["other_http"] is None and picks["junk"] is None
    assert got["typed"] == {"cal.example.org/me": "https://cal.example.org/me",
                            "https://nextcloud.home.arpa/apps/calendar": "https://nextcloud.home.arpa/apps/calendar",
                            "http://cal.example.org": None, "localhost": None, "not an address": None, "": None}
    assert got["sites"] == {"https://accounts.google.com/x": True, "https://google.com/": True,
                            "https://notgoogle.com/": False, "http://calendar.google.com/": False,
                            "https://google.com.evil.example/": False}
