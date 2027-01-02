"""Your real folders in a room: loyd-work's code view and terminal on this computer, and the
window's "desk" machine. The terminal's pseudo-terminal is handed over the socket, so these
run the helper and the window in one process, as the box does across its container wall."""
import os
import threading
import time

import pytest

from test_work import ask, box, work  # noqa: F401  (the helper on a socket, with a code folder)


@pytest.fixture(autouse=True)
def _one_home(box, monkeypatch):
    monkeypatch.setattr(work.helpers, "HIHI_HOME", work.HIHI_HOME)      # helpers.env lives here


def test_look_stays_inside_the_code_folders(box, tmp_path):
    top = ask(box, {"op": "look", "what": "folder", "path": ""})[0]
    assert top["path"] == str(box["code"]) and [r["name"] for r in top["rows"]] == ["garden"]
    one = ask(box, {"op": "look", "what": "folder", "path": box["repo"]})[0]
    assert one["branch"] == "main" and one["root"] == box["repo"]
    assert "hello" in ask(box, {"op": "look", "what": "file", "path": box["repo"] + "/app.py"})[0]["text"]
    (tmp_path / "outside.txt").write_text("not yours to see")
    os.symlink(tmp_path / "outside.txt", box["repo"] + "/link.txt")
    with open(box["repo"] + "/.env", "w") as f:
        f.write("SECRET=1\n")
    for path, said in ((str(tmp_path), "code folders"), (box["repo"] + "/link.txt", "code folders"),
                       (box["repo"] + "/.env", "Kept closed"), ("/etc", "code folders")):
        got = ask(box, {"op": "look", "what": "file" if "." in path.rsplit("/", 1)[-1] else "folder", "path": path})[0]
        assert got["kind"] == "error" and said in got["text"], (path, got)
    with open(box["repo"] + "/app.py", "a") as f:
        f.write("# changed\n")
    ch = ask(box, {"op": "look", "what": "changes", "path": box["repo"]})[0]
    assert [f["name"] for f in ch["files"]] == ["app.py"] and "+# changed" in ch["files"][0]["text"]


def test_the_terminal_is_off_until_switched_on(box):
    said = ask(box, {"op": "term", "cwd": box["repo"]})[0]
    assert said["kind"] == "error" and "is off" in said["text"]
    assert ask(box, {"op": "desk_set", "terminal": True})[0]["terminal"] is True
    assert "HIHI_DESK_TERMINAL=on" in open(os.path.join(work.HIHI_HOME, "helpers.env")).read()
    assert oct(os.stat(os.path.join(work.HIHI_HOME, "helpers.env")).st_mode & 0o777) == "0o600"
    said = ask(box, {"op": "term", "cwd": "/etc"})[0]
    assert said["kind"] == "error" and "code folders" in said["text"]
    assert ask(box, {"op": "desk_set", "terminal": False})[0]["terminal"] is False


@pytest.fixture
def window(box, tmp_path, monkeypatch):
    import gui
    import tools
    from test_gui import Window
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:mastertoken,eve:r:viewtoken")
    monkeypatch.setenv("LOYD_GUI_WORK", box["sock"])
    monkeypatch.setattr(tools, "HOSTED", False)
    monkeypatch.setattr(tools, "_MODE", "readonly")         # the box: Loyd himself changes nothing
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    srv = gui.Server(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    w = Window(srv.server_port)
    assert w.post("/api/login", token="mastertoken")[0] == 200
    yield w, srv
    srv.shutdown()


def _until(w, tid, want, at=0):
    text = ""
    for _ in range(40):
        r = w.get(f"/api/term?id={tid}&at={at}")[1]
        text += r["data"]
        at = r["at"]
        if want in text or r["done"]:
            return text, r
    return text, r


def test_the_window_shows_your_folders_and_opens_your_terminal(window, box, monkeypatch):
    w, srv = window
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-not-for-a-shared-screen")
    me = w.get("/api/me")[1]
    assert me["live"] is False and me["desk"] == {"roots": [str(box["code"])], "terminal": False}
    assert w.get("/api/code?on=desk&path=" + box["repo"])[1]["branch"] == "main"
    assert w.get("/api/code/file?on=desk&path=/etc/passwd")[0] == 400
    assert w.ask("POST", "/api/code/folder", {"place": "local", "id": 1, "on": "desk", "path": box["repo"]})[1]["folder"]["on"] == "desk"
    assert w.get("/api/code/folder?place=local&id=1")[1]["folder"]["path"] == box["repo"]
    assert w.post("/api/term/open", on="desk", tab="t", cols=80, rows=24)[0] == 403          # off
    assert w.post("/api/term/open", tab="t", cols=80, rows=24)[0] == 403                      # Loyd's own: read-only box
    assert w.post("/api/desk", terminal=True)[1]["terminal"] is True
    code, t = w.post("/api/term/open", on="desk", tab="t", cwd=box["repo"], cols=80, rows=24)
    assert code == 200 and t["on"] == "desk" and t["cwd"] == box["repo"]
    w.post("/api/term/write", id=t["id"], data="echo AT=$(pwd) TOK=${LOYD_MCP_TOKENS:-none} G=${GITHUB_TOKEN:-none} H=${HIHI_WORK_DIRS:-none}\r")
    text, _ = _until(w, t["id"], "H=none")
    assert f"AT={box['repo']} TOK=none G=none H=none" in text
    w.post("/api/term/size", id=t["id"], cols=120, rows=40)
    w.post("/api/term/write", id=t["id"], data="stty size\r")
    assert "40 120" in _until(w, t["id"], "40 120")[0]
    w.post("/api/term/write", id=t["id"], data="sleep 30\r")
    time.sleep(0.4)
    w.post("/api/term/write", id=t["id"], data="\x03")
    time.sleep(0.3)
    w.post("/api/term/write", id=t["id"], data="echo ST\"\"OPPED\r")
    assert "STOPPED" in _until(w, t["id"], "STOPPED")[0]
    assert w.post("/api/term/end", id=t["id"])[0] == 200
    _, r = _until(w, t["id"], "\0never")
    assert r["done"] is True
    # switching it off ends what is open and refuses new ones
    t2 = w.post("/api/term/open", on="desk", tab="t2", cols=80, rows=24)[1]
    assert w.post("/api/desk", terminal=False)[1]["terminal"] is False
    assert _until(w, t2["id"], "\0never")[1]["done"] is True
    assert w.post("/api/term/open", on="desk", tab="t3", cols=80, rows=24)[0] == 403


def test_read_only_and_hosted_get_none_of_it(window, box, monkeypatch):
    import tools
    from test_gui import Window
    w, srv = window
    v = Window(srv.server_port)
    assert v.post("/api/login", token="viewtoken")[0] == 200
    assert v.get("/api/me")[1]["desk"] is None
    assert v.get("/api/code?on=desk&path=" + box["repo"])[0] == 403
    assert v.post("/api/desk", terminal=True)[0] == 403
    assert v.post("/api/term/open", on="desk", tab="t", cols=80, rows=24)[0] == 403
    assert not os.path.exists(os.path.join(work.HIHI_HOME, "helpers.env"))
    monkeypatch.setattr(tools, "HOSTED", True)
    assert w.get("/api/me")[1]["desk"] is None
    assert w.get("/api/code?on=desk&path=" + box["repo"])[0] == 403
    assert w.post("/api/term/open", on="desk", tab="t", cols=80, rows=24)[0] == 403
