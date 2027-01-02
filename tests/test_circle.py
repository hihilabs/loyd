"""Backup circle (circle.py): sealed brain.db copies on friends' Loyds, and getting them back.

The friend's Loyd runs as its own process (gui.py, its own memory folder), so the two sides
share nothing but HTTP, as two boxes would."""
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request

import pytest

import brainfile
import circle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytest.importorskip("cryptography")


def _brain(path, projects=("Garden",)):
    brainfile.ensure(str(path))
    con = sqlite3.connect(str(path))
    for p in projects:
        con.execute("INSERT INTO projects (name, description, created, updated) VALUES (?, '', 0, 0)", (p,))
    con.commit()
    con.close()


def _names(path):
    con = sqlite3.connect(str(path))
    try:
        return sorted(r[0] for r in con.execute("SELECT name FROM projects"))
    finally:
        con.close()


# ── the recovery code ────────────────────────────────────────────────────────

def test_code_reads_back_and_catches_typos():
    code = circle.new_code()
    assert len(code) == 39 and code.count("-") == 7
    secret = circle.read_code(code)
    assert circle.read_code(code.lower().replace("-", " ")) == secret       # case and spacing don't matter
    swapped = code.replace("O", "0").replace("I", "1")
    assert circle.read_code(swapped) == secret                               # 0 and 1 are read as O and I
    bad = code[:-1] + ("A" if code[-1] != "A" else "B")
    with pytest.raises(circle.Refused, match="typo"):
        circle.read_code(bad)
    with pytest.raises(circle.Refused, match="32 letters"):
        circle.read_code("ABCD-EFGH")


def test_keys_come_from_the_code_alone():
    code = circle.new_code()
    a, b = circle.keys_from(circle.read_code(code)), circle.keys_from(circle.read_code(code))
    assert a == b
    other = circle.keys_from(circle.read_code(circle.new_code()))
    assert a["owner"] != other["owner"] and a["seal"] != other["seal"]
    assert a["fetch"] not in json.dumps({k: v for k, v in a.items() if k != "fetch" and k != "seal"})


# ── sealing ──────────────────────────────────────────────────────────────────

def test_seal_opens_only_with_its_code_and_unchanged():
    k = circle.keys_from(circle.read_code(circle.new_code()))
    blob = circle.seal(b"SQLite format 3\x00 my whole life", k, version=7, extras={"friends": [{"name": "Shane"}]})
    assert b"my whole life" not in blob and b"Shane" not in blob
    plain, head = circle.open_sealed(blob, k)
    assert plain == b"SQLite format 3\x00 my whole life"
    assert head["brain"] == 7 and head["extras"]["friends"][0]["name"] == "Shane"
    for at in (len(blob) - 1, len(blob) // 2 + 40):
        bent = bytearray(blob)
        bent[at] ^= 1
        with pytest.raises(circle.Refused, match="changed or damaged"):
            circle.open_sealed(bytes(bent), k)
    # the readable front (owner, time) is covered too
    front = blob.replace(b'"brain": 7', b'"brain": 8')
    with pytest.raises(circle.Refused, match="changed or damaged"):
        circle.open_sealed(front, k)
    other = circle.keys_from(circle.read_code(circle.new_code()))
    with pytest.raises(circle.Refused, match="someone else"):
        circle.open_sealed(blob, other)


# ── the lending side, in this process ────────────────────────────────────────

class H(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def _put(token, blob):
    return circle.handle("PUT", "copies", H(Authorization=f"Bearer {token}"), io.BytesIO(blob), len(blob))


def _hello(token, keys):
    body = json.dumps({"owner": keys["owner"], "verifier": keys["verifier"]}).encode()
    return circle.handle("POST", "hello", H(Authorization=f"Bearer {token}"), io.BytesIO(body), len(body))


@pytest.fixture
def lender(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "friend" / "brain.db"))
    monkeypatch.setattr(circle, "THROTTLE", circle.Throttle())
    return tmp_path


def test_door_is_shut_without_a_lend(lender):
    status, answer, _ = circle.handle("GET", "copies", H(), io.BytesIO(), 0)
    assert status == 404


def test_door_checks_the_code_and_the_copy(lender):
    token = circle.lend("binsky", 1024 ** 2)
    k = circle.keys_from(circle.read_code(circle.new_code()))
    assert circle.handle("GET", "copies", H(Authorization="Bearer lend-wrong"), io.BytesIO(), 0)[0] == 401
    assert _put(token, circle.seal(b"x", k))[0] == 409                       # hello first
    assert _hello(token, k)[0] == 200
    status, answer, _ = _put(token, b"not sealed at all" * 10)
    assert status == 400 and "isn't a sealed" in answer["error"]
    other = circle.keys_from(circle.read_code(circle.new_code()))
    assert _put(token, circle.seal(b"x", other))[0] == 409                   # sealed by another code
    assert _hello(token, other)[0] == 409                                    # a lend serves one code
    assert _put(token, b"\0" * (1024 ** 2 + 1))[0] == 413                    # bigger than the lend
    assert not os.listdir(circle._held_dir(circle._find("binsky")[0]))       # nothing half-kept
    # a fetch needs the secret behind the verifier, not the verifier
    fake = H(**{"X-Circle-Owner": k["owner"], "X-Circle-Fetch": k["verifier"]})
    assert circle.handle("GET", "copies", fake, io.BytesIO(), 0)[0] == 401
    real = H(**{"X-Circle-Owner": k["owner"], "X-Circle-Fetch": k["fetch"]})
    assert circle.handle("GET", "copies", real, io.BytesIO(), 0)[0] == 200
    # fetching can read, never delete or send
    assert circle.handle("DELETE", "copies", real, io.BytesIO(), 0)[0] == 404


def test_lend_keeps_newest_copies_within_its_size(lender, monkeypatch):
    monkeypatch.setenv("LOYD_CIRCLE_KEEP", "3")
    token = circle.lend("binsky", 1024 ** 2)
    k = circle.keys_from(circle.read_code(circle.new_code()))
    _hello(token, k)
    lid = circle._find("binsky")[0]
    for _ in range(5):
        assert _put(token, circle.seal(os.urandom(1000), k))[0] == 200
        time.sleep(0.01)
    assert len(circle.held(lid)) == 3
    big = circle.seal(os.urandom(600 * 1024), k)                             # two of these don't fit in 1 MB
    assert _put(token, big)[0] == 200 and _put(token, big)[0] == 200
    left = circle.held(lid)
    assert sum(c["size"] for c in left) <= 1024 ** 2 and len(left) == 1
    assert oct(os.stat(circle._p("circle-lent.json")).st_mode & 0o777) == "0o600"
    assert token not in open(circle._p("circle-lent.json")).read()           # only its hash is kept
    assert circle.stop_lending("binsky") > 0
    assert not os.path.exists(circle._held_dir(lid)) and circle.lends() == {}


def test_too_many_wrong_codes_wait(lender):
    circle.lend("binsky", 1024 ** 2)
    for _ in range(20):
        circle.handle("GET", "copies", H(Authorization="Bearer lend-nope"), io.BytesIO(), 0)
    assert circle.handle("GET", "copies", H(Authorization="Bearer lend-nope"), io.BytesIO(), 0)[0] == 429


def test_addresses():
    assert circle.check_address("https://box.tail1234.ts.net/") == "https://box.tail1234.ts.net/circle/api/"
    assert circle.check_address("http://100.101.102.103:8849").startswith("http://100.101.102.103:8849/")
    for bad in ("http://example.com/", "ftp://x/", "https://u:p@x.ts.net/", "https://x.ts.net/?t=1"):
        with pytest.raises(circle.Refused):
            circle.check_address(bad)


def test_nothing_is_due_without_friends(lender):
    assert circle.due() is False
    circle.start()
    assert circle.due() is False


# ── two boxes: a friend's Loyd in its own process ────────────────────────────

def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def friend_box(tmp_path):
    home = tmp_path / "friend"
    home.mkdir()
    port = _free_port()
    env = {**os.environ, "LOYD_BRAIN_DB": str(home / "brain.db"), "LOYD_GUI_PORT": str(port),
           "LOYD_MCP_TOKENS": "shane:o:friendtoken", "LOYD_CIRCLE_EVERY": "0", "HOME": str(home),
           "LOYD_AUDIT_LOG": "off"}
    env.pop("LOYD_BRAIN_CMD", None)
    _brain(home / "brain.db", ("Shane's own",))

    def run(*args):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "circle.py"), *args], env=env,
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return r.stdout

    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "gui.py")], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}/"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "healthz", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError(proc.stderr.read().decode())
    yield type("Box", (), {"url": url, "run": staticmethod(run), "home": home})
    proc.terminate()
    proc.wait(10)


def test_back_up_to_a_friend_and_restore_on_a_new_box(friend_box, tmp_path, monkeypatch):
    out = friend_box.run("lend", "binsky", "50MB")
    lend_code = next(w for w in out.split() if w.startswith("lend-"))

    # binsky's box
    mine = tmp_path / "binsky" / "brain.db"
    mine.parent.mkdir()
    _brain(mine, ("Garden", "Taxes"))
    monkeypatch.setenv("LOYD_BRAIN_DB", str(mine))
    code = circle.start()
    with pytest.raises(circle.Refused, match="already has"):
        circle.start()
    assert "seal" in json.load(open(circle._p("circle-key")))
    assert code.replace("-", "") not in open(circle._p("circle-key")).read()   # the code itself is not kept
    circle.add("Shane", friend_box.url, lend_code)
    assert circle.friends()[0]["quota"] == 50 * 1024 ** 2
    [r] = circle.push()
    assert r["ok"], r
    assert circle.due(24) is False and circle.due(0.000001) is True

    # what Shane's box holds is sealed: no project names, no lend code
    held = list((friend_box.home / "circle-held").rglob("*.sealed"))
    assert len(held) == 1
    raw = held[0].read_bytes()
    assert b"Garden" not in raw and b"Taxes" not in raw and lend_code.encode() not in raw
    assert "binsky: " in friend_box.run("lending")

    # binsky's box is gone. A new one, with nothing but the code and Shane's address.
    new = tmp_path / "new-box" / "brain.db"
    new.parent.mkdir()
    monkeypatch.setenv("LOYD_BRAIN_DB", str(new))
    wrong = circle.new_code()
    with pytest.raises(circle.Refused):
        circle.restore(friend_box.url, wrong)
    assert not new.exists()
    done = circle.restore(friend_box.url, code)
    assert _names(new) == ["Garden", "Taxes"] and done["counts"]["projects"] == 2
    assert done["friends"] == ["Shane"]                          # it knows its friends again
    [r] = circle.push()                                          # and pushes as binsky, no new lend code
    assert r["ok"], r

    # a copy bent on Shane's disk is refused, never restored
    newest = sorted((friend_box.home / "circle-held").rglob("*.sealed"))[-1]
    bent = bytearray(newest.read_bytes())
    bent[-5] ^= 1
    newest.write_bytes(bytes(bent))
    with pytest.raises(circle.Refused, match="changed or damaged"):
        circle.restore(friend_box.url, code, to=str(tmp_path / "peek.db"))
    assert not (tmp_path / "peek.db").exists()


def test_restore_to_a_file_leaves_memory_alone(friend_box, tmp_path, monkeypatch):
    lend_code = next(w for w in friend_box.run("lend", "binsky", "5MB").split() if w.startswith("lend-"))
    mine = tmp_path / "binsky" / "brain.db"
    mine.parent.mkdir()
    _brain(mine, ("Garden",))
    monkeypatch.setenv("LOYD_BRAIN_DB", str(mine))
    code = circle.start()
    circle.add("Shane", friend_box.url, lend_code)
    circle.push()
    peek = tmp_path / "peek.db"
    circle.restore(friend_box.url, code, to=str(peek))
    assert _names(peek) == ["Garden"] and _names(mine) == ["Garden"]
    with pytest.raises(circle.Refused, match="already there"):
        circle.restore(friend_box.url, code, to=str(peek))


def test_stopping_from_either_side(friend_box, tmp_path, monkeypatch):
    lend_code = next(w for w in friend_box.run("lend", "binsky", "5MB").split() if w.startswith("lend-"))
    mine = tmp_path / "binsky" / "brain.db"
    mine.parent.mkdir()
    _brain(mine)
    monkeypatch.setenv("LOYD_BRAIN_DB", str(mine))
    circle.start()
    circle.add("Shane", friend_box.url, lend_code)
    assert circle.push()[0]["ok"]

    # Shane stops lending: the copies go at once and binsky's next push says so
    assert "Stopped lending to binsky" in friend_box.run("stop-lending", "binsky")
    assert not list((friend_box.home / "circle-held").rglob("*.sealed"))
    [r] = circle.push()
    assert not r["ok"] and r["said"] == "stopped lending you space"

    # binsky drops a friend: their Loyd deletes the copies
    lend_code = next(w for w in friend_box.run("lend", "binsky", "5MB").split() if w.startswith("lend-"))
    circle.add("Shane", friend_box.url, lend_code)
    assert circle.push()[0]["ok"]
    assert "deleted on their Loyd" in circle.drop("Shane")
    assert not list((friend_box.home / "circle-held").rglob("*.sealed")) and circle.friends() == []


def test_friend_box_unreachable_is_reported_not_raised(tmp_path, monkeypatch):
    mine = tmp_path / "binsky" / "brain.db"
    mine.parent.mkdir()
    _brain(mine)
    monkeypatch.setenv("LOYD_BRAIN_DB", str(mine))
    circle.start()
    circle._save_friends([{"name": "Geoff", "address": f"http://127.0.0.1:{_free_port()}/circle/api/",
                           "code": "lend-" + "x" * 32, "last": None}])
    [r] = circle.push()
    assert not r["ok"] and "couldn't reach" in r["said"]


def test_the_window_does_not_let_a_cookie_in(friend_box):
    # the window's own sign-in means nothing at the circle door
    req = urllib.request.Request(friend_box.url + "circle/api/copies", headers={"Cookie": "hihi=anything"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code in (401, 404)
