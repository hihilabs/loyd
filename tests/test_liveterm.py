"""The live terminal in a room (liveterm.py and its /api/term routes in gui.py)."""
import threading
import time

import pytest

import gui
import liveterm
import tools
from test_gui import Window


def _read_until(w, tid, want, at=0, most=10):
    """What the terminal wrote, until `want` shows up. -> (text, at)."""
    seen, end = "", time.time() + most
    while time.time() < end:
        code, r = w.get(f"/api/term?id={tid}&at={at}")
        assert code == 200, r
        seen += r["data"]
        at = r["at"]
        if want in seen or r["done"]:
            return seen, at
    return seen, at


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:mastertoken,eve:r:viewtoken,bob:o:othertoken")
    monkeypatch.setenv("LOYD_SECRET_TOKEN", "sup3rs3cr3tvalue")
    monkeypatch.setenv("SHELL", "/bin/bash")
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    monkeypatch.setattr(tools, "_MODE", "operator")
    monkeypatch.setattr(tools, "HOSTED", False)
    srv = gui.Server(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    yield srv
    liveterm.end_all()
    srv.shutdown()


def _sign_in(server, token):
    w = Window(server.server_port)
    assert w.post("/api/login", token=token)[0] == 200
    return w


def test_a_real_shell_runs_in_the_projects_folder_and_keeps_no_secrets(server, tmp_path):
    w = _sign_in(server, "mastertoken")
    assert w.get("/api/me")[1]["live"] is True
    code, t = w.post("/api/term/open", place="local", tab="local/3", cwd=str(tmp_path), cols=90, rows=20)
    assert code == 200 and t["new"] is True, t
    w.post("/api/term/write", id=t["id"], data="echo here:$PWD; tty; env | grep -c s3cr3t; echo $TERM\r")
    seen, at = _read_until(w, t["id"], "xterm-256color")
    assert f"here:{tmp_path}" in seen and "/dev/pts/" in seen
    assert "sup3rs3cr3tvalue" not in seen and "\r\n0\r\n" in seen
    # Ctrl-C stops what runs in it (signals the server ignores are not passed on)
    w.post("/api/term/write", id=t["id"], data="sleep 30; echo SL\"\"EPT\r")
    time.sleep(0.5)
    w.post("/api/term/write", id=t["id"], data="\x03")
    time.sleep(0.5)                                     # Ctrl-C also throws away what was typed after it
    w.post("/api/term/write", id=t["id"], data="echo STO\"\"PPED\r")
    seen, at = _read_until(w, t["id"], "STOPPED", at)
    assert "SLEPT" not in seen and "STOPPED" in seen
    # the same tab opens the same shell again, and says it isn't new
    again = w.post("/api/term/open", place="local", tab="local/3", cols=90, rows=20)[1]
    assert again["id"] == t["id"] and again["new"] is False
    assert [x["id"] for x in liveterm.mine("andrew")] == [t["id"]]
    # a size change reaches the shell
    w.post("/api/term/size", id=t["id"], cols=120, rows=33)
    w.post("/api/term/write", id=t["id"], data="stty size\r")
    assert "33 120" in _read_until(w, t["id"], "33 120", at)[0]
    # exit ends it, and the page hears so
    w.post("/api/term/write", id=t["id"], data="exit\r")
    seen, at = _read_until(w, t["id"], "never-said", at)
    assert w.get(f"/api/term?id={t['id']}&at={at}")[1]["done"] is True


def test_only_the_person_who_opened_it_sees_or_types_in_it(server):
    a, b = _sign_in(server, "mastertoken"), _sign_in(server, "othertoken")
    t = a.post("/api/term/open", place="local", tab="x")[1]
    assert b.get(f"/api/term?id={t['id']}&at=0")[0] == 404
    assert b.post("/api/term/write", id=t["id"], data="touch /tmp/nope\r")[0] == 404
    assert b.post("/api/term/end", id=t["id"])[0] == 404
    assert liveterm.mine("bob") == []
    assert a.post("/api/term/end", id=t["id"])[0] == 200


def test_no_terminal_for_read_only_people_a_looking_box_or_a_hosted_copy(server, monkeypatch):
    v = _sign_in(server, "viewtoken")
    assert v.get("/api/me")[1]["live"] is False
    code, r = v.post("/api/term/open", place="local", tab="x")
    assert code == 403 and "read-only" in r["error"]
    o = _sign_in(server, "mastertoken")
    monkeypatch.setattr(tools, "_MODE", "readonly")
    code, r = o.post("/api/term/open", place="local", tab="x")
    assert code == 403 and "LOYD_MODE" in r["error"]
    monkeypatch.setattr(tools, "_MODE", "operator")
    monkeypatch.setattr(tools, "HOSTED", True)
    assert o.post("/api/term/open", place="local", tab="x")[0] == 403


def test_a_page_can_not_open_one_without_the_windows_header(server):
    o = _sign_in(server, "mastertoken")
    r = o.ask("POST", "/api/term/open", {"place": "local", "tab": "x"}, headers={"X-Hihi": "0"}, raw=True)
    assert r.status == 403
    assert liveterm.mine("andrew") == []


def test_at_most_a_few_at_once_and_a_huge_paste_is_refused(server, monkeypatch):
    monkeypatch.setattr(liveterm, "MOST", 2)
    o = _sign_in(server, "mastertoken")
    t = o.post("/api/term/open", place="local", tab="a")[1]
    assert o.post("/api/term/open", place="local", tab="b")[0] == 200
    code, r = o.post("/api/term/open", place="local", tab="c")
    assert code == 403 and "End one first" in r["error"]
    code, r = o.post("/api/term/write", id=t["id"], data="x" * (liveterm.WRITE_MOST + 1))
    assert code == 400 and "too much" in r["error"]
