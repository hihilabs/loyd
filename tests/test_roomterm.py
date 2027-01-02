"""Terminals in a room: the owner shows one for everyone in the room to watch, and opens a sandbox
for one friend (binsky 2027-01-01: "Watch, plus a sandbox for them"). Friends use their room
sign-in only. The sandbox is the helper's bubblewrap jail; it is skipped where bwrap isn't there."""
import hashlib
import http.client
import json
import os
import shutil
import threading
import time
import uuid

import pytest

from test_work import ask, box, work  # noqa: F401
from test_desk import _one_home, _until  # noqa: F401

BOARD = str(uuid.uuid4())
OTHER = str(uuid.uuid4())


def _token(person):
    import boards
    raw = "hihilk_" + os.urandom(16).hex()
    boards._q("INSERT INTO board_tokens (person, label, digest, created) VALUES (?,?,?,?)",
              (person, "t", boards._digest(raw), time.time()), write=True)
    return raw


@pytest.fixture
def room(box, tmp_path, monkeypatch):
    import boards
    import gui
    import localbrain
    import tools
    from test_gui import Window
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:mastertoken,eve:r:viewtoken")
    monkeypatch.setenv("LOYD_GUI_WORK", box["sock"])
    monkeypatch.setattr(tools, "HOSTED", False)
    monkeypatch.setattr(tools, "_MODE", "readonly")
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    srv = gui.Server(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    assert localbrain.enabled()
    owner = boards._person_row("window:andrew", "Andrew")
    dexter = boards._person_row("tailscale:dexter", "Dexter")
    stranger = boards._person_row("tailscale:eve", "Eve")
    for b, people in ((BOARD, (owner, dexter)), (OTHER, (owner, stranger))):
        boards._q("INSERT INTO locked_boards (id, owner, name_data, created) VALUES (?,?,?,?)", (b, owner, "x", time.time()), write=True)
        for p in people:
            boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (b, p, time.time()), write=True)
    w = Window(srv.server_port)
    assert w.post("/api/login", token="mastertoken")[0] == 200
    assert w.post("/api/desk", terminal=True)[1]["terminal"] is True
    yield {"w": w, "port": srv.server_port, "dexter": dexter, "eve": stranger, "dtok": _token(dexter), "etok": _token(stranger)}
    import liveterm
    liveterm.end_all()
    srv.shutdown()


def guest(port, token, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request(method, "/ideas/api/" + path, json.dumps(body) if body is not None else None,
              {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def _read(port, token, path, want):
    r = {}
    for _ in range(20):
        r = guest(port, token, "GET", path + "?at=0")[1]
        if want in r.get("data", "") or r.get("done"):
            break
    return r


def test_friends_watch_a_shown_terminal_and_never_type(room, box):
    w, port = room["w"], room["port"]
    t = w.post("/api/term/open", on="desk", tab="t", cwd=box["repo"], cols=90, rows=20)[1]
    p = f"boards/{BOARD}/terminals/{t['id']}"
    assert guest(port, room["dtok"], "GET", f"boards/{BOARD}/terminals")[1]["terminals"] == []
    assert guest(port, room["dtok"], "GET", p)[0] == 404                        # not shown yet
    assert w.post("/api/term/show", id=t["id"], board=OTHER.upper())[1]["room"] == OTHER           # a room Andrew is in
    assert w.post("/api/term/show", id=t["id"], board=str(uuid.uuid4()))[0] == 403                 # one he isn't
    assert w.post("/api/term/show", id=t["id"], board=BOARD)[1]["room"] == BOARD
    seen = guest(port, room["dtok"], "GET", f"boards/{BOARD}/terminals")[1]["terminals"]
    assert [(x["id"], x["sandbox"], x["yours"]) for x in seen] == [(t["id"], False, False)]
    assert "cwd" not in seen[0] and "user" not in seen[0]                       # nothing of the owner's folders
    w.post("/api/term/write", id=t["id"], data="echo SH\"\"OWN\r")
    r = _read(port, room["dtok"], p, "SHOWN")
    assert "SHOWN" in r["data"] and r["cols"] == 90
    # Dexter can't type in it; Eve isn't in this room; no room sign-in, no answer
    assert guest(port, room["dtok"], "POST", p + "/write", {"data": "echo typed-by-a-watcher\r"})[0] == 403
    assert guest(port, room["dtok"], "POST", p + "/size", {"cols": 20, "rows": 5})[0] == 403
    assert guest(port, room["etok"], "GET", f"boards/{BOARD}/terminals")[0] == 404
    assert guest(port, "hihilk_wrong", "GET", f"boards/{BOARD}/terminals")[0] == 401
    assert w.get(f"/ideas/api/boards/{BOARD}/terminals")[0] == 401               # a window cookie is no room sign-in
    assert w.post("/api/term/show", id=t["id"], board=None)[1]["room"] is None
    assert guest(port, room["dtok"], "GET", p)[0] == 404
    w.post("/api/term/end", id=t["id"])


def test_a_sandbox_is_for_one_friend_in_the_room(room, box):
    w, port = room["w"], room["port"]
    assert w.post("/api/term/sandbox", board=BOARD, person=room["eve"], cwd=box["repo"])[0] == 404   # not in this room
    assert w.post("/api/term/sandbox", board=BOARD, person=room["dexter"], cwd=str(box["code"]))[0] == 403  # all of them
    assert [x["name"] for x in w.get(f"/api/term/room?board={BOARD}")[1]["people"]] == ["Dexter"]
    if not shutil.which("bwrap"):
        said = w.post("/api/term/sandbox", board=BOARD, person=room["dexter"], cwd=box["repo"])
        assert said[0] == 403 and "bubblewrap" in said[1]["error"]
        pytest.skip("bwrap isn't installed here")
    code, t = w.post("/api/term/sandbox", board=BOARD, person=room["dexter"], cwd=box["repo"], cols=80, rows=24)
    assert code == 200 and t["sandbox"] == room["dexter"] and t["room"] == BOARD, t
    seen = guest(port, room["dtok"], "GET", f"boards/{BOARD}/terminals")[1]["terminals"]
    assert seen[0]["yours"] is True and seen[0]["sandbox"] is True
    p = f"boards/{BOARD}/terminals/{t['id']}"
    run = ("echo A=$(pwd) F=$(ls) H=$(ls /home) R=$(ls -d /root 2>/dev/null || echo noroot) "
           "E=${LOYD_MCP_TOKENS:-none} N=$(getent hosts example.com || echo nonet) D=$(ls /dev | grep -c nvidia) Z=e\"\"nd\r")
    assert guest(port, room["dtok"], "POST", p + "/write", {"data": run})[0] == 200
    text = _read(port, room["dtok"], p, " Z=end")["data"]
    assert "A=/home/friend/garden F=app.py H=friend R=noroot E=none N=nonet D=0 Z=end" in text, text[-600:]
    guest(port, room["dtok"], "POST", p + "/write", {"data": "echo '# from the sandbox' >> app.py\r"})
    time.sleep(0.5)
    assert "# from the sandbox" in open(os.path.join(box["repo"], "app.py")).read()     # the project's folder, really
    guest(port, room["dtok"], "POST", p + "/write", {"data": "sleep 30\r"})             # Ctrl-C reaches the jail
    time.sleep(0.4)
    guest(port, room["dtok"], "POST", p + "/write", {"data": "\x03"})
    time.sleep(0.3)
    guest(port, room["dtok"], "POST", p + "/write", {"data": "echo BA\"\"CK\r"})
    assert "BACK" in _read(port, room["dtok"], p, "BACK")["data"]
    assert "BACK" in _until(w, t["id"], "BACK")[0]                               # the owner watches it too
    assert w.post("/api/term/end", id=t["id"])[0] == 200                          # and takes it back
    assert _read(port, room["dtok"], p, "\0never")["done"] is True
    assert guest(port, room["dtok"], "POST", p + "/write", {"data": "x"})[0] == 400


def test_hihilabs_code_gets_no_sandbox(room, box):
    from test_work import _git
    _git(box["repo"], "remote", "add", "origin", "git@github-hihi-labs:hihilabs/hihi.labs.git")
    said = room["w"].post("/api/term/sandbox", board=BOARD, person=room["dexter"], cwd=box["repo"])
    assert said[0] == 403 and "hihilabs" in said[1]["error"]


def test_a_project_rooms_sandbox_opens_only_on_that_projects_folder(room, box):
    """The window says which project a room belongs to and where its folder is, and the sandbox goes
    there whatever page asked: never another project's folder (binsky 2027-01-02, finding the terminal)."""
    w = room["w"]
    seen = w.get(f"/api/term/room?board={BOARD}")[1]
    assert seen["project"] is None and seen["folder"] is None and seen["desk"]["terminal"] is True
    assert w.post("/api/room", place="local", id=7, board=BOARD, name="Garden")[0] == 200
    assert w.get(f"/api/term/room?board={BOARD}")[1]["project"] == {"place": "local", "project": "7", "name": "Garden"}
    none = w.post("/api/term/sandbox", board=BOARD, person=room["dexter"])
    assert none[0] == 400 and "Use this folder" in none[1]["error"]              # no folder kept for it yet
    assert w.ask("POST", "/api/code/folder", {"place": "local", "id": 7, "on": "desk", "path": box["repo"]})[0] == 200
    assert w.get(f"/api/term/room?board={BOARD}")[1]["folder"] == box["repo"]
    other = os.path.join(str(box["code"]), "other")
    os.makedirs(other)
    wrong = w.post("/api/term/sandbox", board=BOARD, person=room["dexter"], cwd=other)
    assert wrong[0] == 400 and "Garden" in wrong[1]["error"] and box["repo"] in wrong[1]["error"]
    if not shutil.which("bwrap"):
        pytest.skip("bwrap isn't installed here")
    code, t = w.post("/api/term/sandbox", board=BOARD, person=room["dexter"], cols=80, rows=24)       # no folder sent
    assert code == 200 and t["sandbox"] == room["dexter"] and t["cwd"] == box["repo"], t
    assert w.post("/api/term/end", id=t["id"])[0] == 200
