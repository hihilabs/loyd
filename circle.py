#!/usr/bin/env python3
"""
Backup circle (2027-01-02): friends who choose to lend backup space keep a sealed copy of
each other's memory file (brain.db), on their own Loyd, over Tailscale.

binsky: "only for the shared folks that also wanna allow back up space for others in the
circle. we can start small and go from there." So: nothing leaves the circle (no cloud, no
storage network, no account anywhere), and nobody holds anything they didn't offer space for.

Two sides, and one Loyd can be both:

  you    `start` once: Loyd shows a recovery code ONE time. Write it down. It is the only
         thing you need to get your memory back on a new box, with any one friend's address.
         `add NAME ADDRESS LEND-CODE` for each friend who lends you space, then `push` (the
         window's server also pushes once a day by itself when you have friends added).
  friend `lend NAME SIZE` gives a lend code for one person with room for SIZE (like 200MB).
         `lending` shows who uses how much. `stop-lending NAME` deletes their copies at once.

What a friend holds is sealed on your box before it is sent (ChaCha20-Poly1305, a key worked
out from your recovery code). They see its size and when it came, nothing else. Their box
never has the key and never could open it.

Whole copies, not pieces. Split-into-pieces storage (like Sia's 10 of 30) only saves space
when there are many holders: with two or three friends, a whole copy at each one survives
every friend but one going away, while pieces would need most of them. Memory files are
small, so space is not the problem. Pieces can come later for big room files.

The recovery code: 15 random bytes and 5 bytes of check, 32 letters in 8 groups. From it:
the sealing key, your circle id (so a friend's box knows which copies are yours without
a name), and a fetch secret (a friend's box keeps only its hash, and hands your copies to
anyone who shows the secret, so a new box needs nothing but the code and the address).
Lose the code and the copies can't be opened by anyone, you included.

  state, beside the memory file (the same folder as gui-places.json), all 0600:
    circle.json       your side: the friends you push to, their addresses and lend codes
    circle-key        your sealing key (made from the code; the code itself is not kept)
    circle-lent.json  their side: who you lend to, how much, hashes of the codes
    circle-held/      the sealed copies you hold for them, one folder each

The door: /circle/api/ on the window's server (gui.py), the same address rooms use. Lend
codes are stored hashed and compared in constant time; wrong tries are throttled.

Env:  LOYD_CIRCLE_KEEP (3) copies each friend keeps of you
      LOYD_CIRCLE_EVERY (24) hours between the window's own pushes; 0 = only by hand
Run:  python circle.py help
Stdlib, plus the `cryptography` package (already in the Loyd image, requirements-mcp.txt)
for the sealing only.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import brainfile                                   # noqa: E402
import localbrain                                  # noqa: E402

MAGIC = b"LOYD-CIRCLE-1\n"
MOST = 2 * 1024 ** 3                  # no lend is bigger than 2 GB, no copy is bigger than its lend
MOST_PLAIN = 1024 ** 3                # a memory file over 1 GB is not sealed in one piece
CHUNK = 1 << 20


class Refused(Exception):
    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


# ── where things are ─────────────────────────────────────────────────────────

def state_dir():
    db = localbrain.db_path()
    return os.path.dirname(os.path.abspath(db)) if db else os.path.expanduser("~/.loyd")


def _p(name):
    return os.path.join(state_dir(), name)


def _load(name, default):
    try:
        with open(_p(name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, raw):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.{secrets.token_hex(4)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    os.replace(tmp, path)


def _save(name, value):
    _write(_p(name), json.dumps(value, indent=1).encode())


_lock = threading.Lock()              # one writer of circle-lent.json / circle.json at a time


def _keep():
    try:
        return max(1, int(os.getenv("LOYD_CIRCLE_KEEP", "") or 3))
    except ValueError:
        return 3


def size_of(text):
    """'200MB', '1.5GB', '500 mb' -> bytes."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kmg]?)b?\s*", str(text).lower())
    if not m:
        raise Refused("Give a size like 200MB or 1GB.")
    n = int(float(m.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2)])
    if not 1024 ** 2 <= n <= MOST:
        raise Refused("Lend between 1MB and 2GB.")
    return n


def human(n):
    for unit, size in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= size:
            return f"{n / size:.1f} {unit}".replace(".0 ", " ")
    return f"{n} bytes"


# ── the recovery code and what comes from it ─────────────────────────────────

_FIX = str.maketrans({"0": "O", "1": "I", "8": "B"})


def new_code():
    secret = secrets.token_bytes(15)
    raw = secret + hashlib.sha256(b"loyd circle check" + secret).digest()[:5]
    letters = base64.b32encode(raw).decode()
    return "-".join(letters[i:i + 4] for i in range(0, 32, 4))


def read_code(code):
    """The 15 secret bytes in a code, or Refused when it was typed wrong."""
    letters = re.sub(r"[^A-Z2-7]", "", str(code).upper().translate(_FIX))
    if len(letters) != 32:
        raise Refused("A recovery code has 32 letters and numbers (8 groups of 4).")
    raw = base64.b32decode(letters)
    secret, check = raw[:15], raw[15:]
    if not hmac.compare_digest(check, hashlib.sha256(b"loyd circle check" + secret).digest()[:5]):
        raise Refused("That recovery code has a typo somewhere.")
    return secret


def _derive(secret, what):
    return hmac.new(secret, b"loyd circle v1 " + what, hashlib.sha256).digest()


def keys_from(secret):
    """The code is 120 random bits, so a plain keyed hash is enough to split it (no slow KDF)."""
    fetch = _derive(secret, b"fetch")
    return {"seal": _derive(secret, b"seal"),
            "fetch": fetch.hex(),
            "owner": hashlib.sha256(b"owner" + fetch).hexdigest()[:32],
            "verifier": hashlib.sha256(fetch).hexdigest()}


def _my_keys():
    try:
        with open(_p("circle-key"), "rb") as f:
            raw = f.read()
    except OSError:
        raise Refused("This Loyd has no backup circle yet. Run `start` first.")
    return json.loads(raw)


def _keys_out(k):
    return {**k, "seal": bytes.fromhex(k["seal"])}


# ── sealing ──────────────────────────────────────────────────────────────────

def _aead(key):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    except ImportError:
        raise Refused("Sealing needs the cryptography package (pip install -r requirements-mcp.txt).")
    return ChaCha20Poly1305(key)


def seal(plain, keys, at=None, version=0, extras=None):
    """extras (sealed with it): your friends list, so a restored box can push again."""
    if len(plain) > MOST_PLAIN:
        raise Refused("That memory file is over 1 GB, too big for one sealed copy.")
    more = json.dumps(extras or {}).encode()
    plain = len(more).to_bytes(4, "big") + more + plain
    head = json.dumps({"owner": keys["owner"], "at": int(at or time.time()), "brain": version},
                      sort_keys=True).encode()
    front = MAGIC + len(head).to_bytes(4, "big") + head
    nonce = secrets.token_bytes(12)
    return front + nonce + _aead(keys["seal"]).encrypt(nonce, zlib.compress(plain, 6), front)


def head_of(blob):
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 4:
        raise Refused("That isn't a sealed Loyd copy.")
    n = int.from_bytes(blob[len(MAGIC):len(MAGIC) + 4], "big")
    if n > 4096 or len(blob) < len(MAGIC) + 4 + n + 12 + 16:
        raise Refused("That isn't a sealed Loyd copy.")
    try:
        return json.loads(blob[len(MAGIC) + 4:len(MAGIC) + 4 + n]), len(MAGIC) + 4 + n
    except ValueError:
        raise Refused("That isn't a sealed Loyd copy.")


def open_sealed(blob, keys):
    head, end = head_of(blob)
    if head.get("owner") != keys["owner"]:
        raise Refused("That copy belongs to someone else's code.")
    try:
        from cryptography.exceptions import InvalidTag
    except ImportError:
        raise Refused("Opening needs the cryptography package (pip install -r requirements-mcp.txt).")
    try:
        packed = _aead(keys["seal"]).decrypt(blob[end:end + 12], blob[end + 12:], blob[:end])
    except InvalidTag:
        raise Refused("That copy was changed or damaged after it was sealed, so it wasn't used.")
    inner = zlib.decompress(packed)
    n = int.from_bytes(inner[:4], "big")
    return inner[4 + n:], {**head, "extras": json.loads(inner[4:4 + n] or b"{}")}


# ── the lending side: the door on the window's server ────────────────────────

class Throttle:
    def __init__(self, most=20, window=600):
        self.most, self.window, self.fails, self.lock = most, window, [], threading.Lock()

    def blocked(self):
        with self.lock:
            self.fails = [t for t in self.fails if time.time() - t < self.window]
            return len(self.fails) >= self.most

    def fail(self):
        with self.lock:
            self.fails.append(time.time())


THROTTLE = Throttle()


def _hash(token):
    return hashlib.sha256(b"loyd circle lend " + token.encode()).hexdigest()


def lends():
    return _load("circle-lent.json", {})


def _held_dir(lid):
    return os.path.join(state_dir(), "circle-held", lid)


def held(lid):
    """Copies held for one lend, newest first: [{id, size, at}]."""
    folder = _held_dir(lid)
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in names:
        m = re.fullmatch(r"(\d{19})-([0-9a-f]{8})\.sealed", n)
        if m:
            out.append({"id": n[:-len(".sealed")], "size": os.path.getsize(os.path.join(folder, n)),
                        "at": int(m.group(1)) // 10 ** 9})
    return sorted(out, key=lambda c: c["id"], reverse=True)


def _used(lid):
    return sum(c["size"] for c in held(lid))


def lend(name, size):
    """Start lending SIZE to one person. Returns the lend code, shown once."""
    name = re.sub(r"\s+", " ", str(name)).strip()[:60]
    if not name:
        raise Refused("Give the person's name.")
    quota = size_of(size) if not isinstance(size, int) else size
    token = "lend-" + secrets.token_urlsafe(24)
    with _lock:
        all_ = lends()
        if any(v["name"].lower() == name.lower() for v in all_.values()):
            raise Refused(f"You already lend space to {name}. Stop that first to start again.")
        lid = secrets.token_hex(8)
        all_[lid] = {"name": name, "quota": quota, "hash": _hash(token), "owner": None,
                     "verifier": None, "created": int(time.time()), "last": None}
        _save("circle-lent.json", all_)
    return token


def _find(name):
    for lid, v in lends().items():
        if v["name"].lower() == str(name).strip().lower():
            return lid, v
    raise Refused(f"You don't lend space to anyone called {name}.", 404)


def stop_lending(name):
    """Deletes their copies now and forgets the lend code. Returns what was freed."""
    with _lock:
        lid, v = _find(name)
        freed = _used(lid)
        shutil.rmtree(_held_dir(lid), ignore_errors=True)
        all_ = lends()
        all_.pop(lid, None)
        _save("circle-lent.json", all_)
    return freed


def lending():
    return [{"name": v["name"], "quota": v["quota"], "used": _used(lid), "copies": len(held(lid)),
             "last": v.get("last"), "joined": bool(v.get("owner"))} for lid, v in lends().items()]


def _who(headers):
    """(lid, lend, how) for a request, how = 'lend' (their lend code) or 'fetch' (recovery)."""
    if THROTTLE.blocked():
        raise Refused("Too many wrong tries. Wait 10 minutes.", 429)
    auth = headers.get("Authorization") or ""
    if auth.startswith("Bearer "):
        given = _hash(auth[7:].strip())
        for lid, v in lends().items():
            if hmac.compare_digest(v["hash"], given):
                return lid, v, "lend"
    owner, secret = headers.get("X-Circle-Owner") or "", headers.get("X-Circle-Fetch") or ""
    if owner and secret:
        want = hashlib.sha256(bytes.fromhex(secret) if re.fullmatch(r"[0-9a-f]{64}", secret) else b"").hexdigest()
        for lid, v in lends().items():
            if v.get("owner") == owner and v.get("verifier") and hmac.compare_digest(v["verifier"], want):
                return lid, v, "fetch"
    THROTTLE.fail()
    raise Refused("That lend code isn't right, or this friend stopped lending you space.", 401)


def _body_json(rfile, n):
    if not 0 <= n <= 4096:
        raise Refused("too big", 413)
    try:
        data = json.loads(rfile.read(n) or b"{}")
    except ValueError:
        raise Refused("not JSON")
    if not isinstance(data, dict):
        raise Refused("not a JSON object")
    return data


def _take(lid, v, rfile, n):
    """Store one sealed copy: checked for shape and owner, kept within the lend, oldest out."""
    if n <= 0:
        raise Refused("nothing was sent")
    if n > v["quota"]:
        raise Refused(f"That copy ({human(n)}) is bigger than the {human(v['quota'])} lent.", 413)
    folder = _held_dir(lid)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, part = tempfile.mkstemp(prefix=".in-", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            left, first = n, b""
            while left:
                got = rfile.read(min(CHUNK, left))
                if not got:
                    raise Refused("the copy stopped halfway")
                if len(first) < 8192:
                    first += got[:8192 - len(first)]
                f.write(got)
                left -= len(got)
        try:
            head, _ = head_of(first + b"\0" * 64)
        except Refused:
            raise Refused("That isn't a sealed Loyd copy, so it wasn't kept.")
        if head.get("owner") != v.get("owner"):
            raise Refused("That copy was sealed with another recovery code than the one this lend knows.", 409)
        cid = f"{time.time_ns():019d}-{secrets.token_hex(4)}"        # sorts by arrival
        os.replace(part, os.path.join(folder, cid + ".sealed"))
    finally:
        if os.path.exists(part):
            os.unlink(part)
    mine = held(lid)
    while len(mine) > _keep() or (len(mine) > 1 and sum(c["size"] for c in mine) > v["quota"]):
        os.unlink(os.path.join(folder, mine.pop()["id"] + ".sealed"))
    with _lock:
        all_ = lends()
        if lid in all_:
            all_[lid]["last"] = int(time.time())
            _save("circle-lent.json", all_)
    return {"id": cid, "kept": len(mine), "used": sum(c["size"] for c in mine), "quota": v["quota"]}


def handle(method, path, headers, rfile, n):
    """(status, answer, raw) for /circle/api/<path>. raw is a file to send as it is, or None."""
    try:
        if not lends():
            raise Refused("This Loyd doesn't lend backup space.", 404)
        lid, v, how = _who(headers)
        if path == "hello" and method == "POST" and how == "lend":
            data = _body_json(rfile, n)
            owner, verifier = str(data.get("owner", "")), str(data.get("verifier", ""))
            if not (re.fullmatch(r"[0-9a-f]{32}", owner) and re.fullmatch(r"[0-9a-f]{64}", verifier)):
                raise Refused("hello needs owner and verifier")
            with _lock:
                all_ = lends()
                if all_[lid].get("owner") not in (None, owner):
                    raise Refused("This lend is already used by another recovery code. "
                                  "Ask your friend for a new lend code.", 409)
                all_[lid].update(owner=owner, verifier=verifier)
                _save("circle-lent.json", all_)
            return 200, {"ok": True, "quota": v["quota"], "used": _used(lid), "name": v["name"]}, None
        if path == "copies" and method == "GET":
            return 200, {"quota": v["quota"], "used": _used(lid), "copies": held(lid)}, None
        if path == "copies" and method == "PUT" and how == "lend":
            if not v.get("owner"):
                raise Refused("Say hello first.", 409)
            return 200, _take(lid, v, rfile, n), None
        if path == "copies" and method == "DELETE" and how == "lend":
            freed = _used(lid)
            shutil.rmtree(_held_dir(lid), ignore_errors=True)
            return 200, {"ok": True, "freed": freed}, None
        m = re.fullmatch(r"copies/(\d{19}-[0-9a-f]{8})", path)
        if m and method == "GET":
            file = os.path.join(_held_dir(lid), m.group(1) + ".sealed")
            if not os.path.isfile(file):
                raise Refused("no such copy", 404)
            return 200, None, file
        raise Refused("nothing here", 404)
    except Refused as e:
        return e.status, {"error": str(e)}, None


# ── your side: pushing to friends and getting it back ────────────────────────

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def check_address(url):
    """A friend's Loyd window address. https anywhere; plain http only inside your own network."""
    url = (url or "").strip()
    try:
        u = urlsplit(url)
        host = u.hostname or ""
        u.port
    except ValueError:
        raise Refused("That address doesn't look right.")
    if u.scheme not in ("http", "https") or not host or u.username or u.password or u.query or u.fragment:
        raise Refused("Give your friend's Loyd address like https://their-box.tailnet.ts.net/")
    if u.scheme == "http":
        try:
            ip = ipaddress.ip_address(host)
            near = ip.is_loopback or ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")
        except ValueError:
            near = host in ("localhost",) or host.endswith(".ts.net") or "." not in host
        if not near:
            raise Refused("Use https for that address: over plain http anyone on the way could read the lend code.")
    return f"{u.scheme}://{u.netloc}/circle/api/"


def _call(base, path, method="GET", body=None, headers=None, timeout=60, raw=False):
    req = urllib.request.Request(base + path, data=body, method=method, headers=dict(headers or {}))
    try:
        with _opener.open(req, timeout=timeout) as r:
            data = r.read()
            return data if raw else json.loads(data or b"{}")
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read()).get("error")
        except (ValueError, AttributeError):
            said = None
        raise Refused(said or f"their Loyd said {e.code}", e.code)
    except (urllib.error.URLError, OSError) as e:
        raise Refused(f"couldn't reach it ({getattr(e, 'reason', e)})", 503)


def _lend_h(friend):
    return {"Authorization": f"Bearer {friend['code']}"}


def start():
    """Make this Loyd's recovery code. Returns the code: show it once, keep only the keys."""
    if os.path.exists(_p("circle-key")):
        raise Refused("This Loyd already has a backup circle. Its recovery code was shown when it started.")
    code = new_code()
    use_code(code)
    return code


def use_code(code):
    """Keep the keys from a code (start, or after a restore on a new box)."""
    k = keys_from(read_code(code))
    _write(_p("circle-key"), json.dumps({**k, "seal": k["seal"].hex()}).encode())
    return k["owner"]


def friends():
    return _load("circle.json", {"friends": []})["friends"]


def _save_friends(fr):
    _save("circle.json", {"friends": fr})


def add(name, address, lend_code):
    name = re.sub(r"\s+", " ", str(name)).strip()[:60]
    if not name:
        raise Refused("Give your friend's name.")
    base = check_address(address)
    code = str(lend_code).strip()
    if not re.fullmatch(r"lend-[A-Za-z0-9_-]{20,64}", code):
        raise Refused("A lend code starts with lend- (your friend's Loyd shows it once).")
    k = _my_keys()
    friend = {"name": name, "address": base, "code": code}
    said = _call(base, "hello", "POST", json.dumps({"owner": k["owner"], "verifier": k["verifier"]}).encode(),
                 {**_lend_h(friend), "Content-Type": "application/json"})
    with _lock:
        fr = [f for f in friends() if f["name"].lower() != name.lower()]
        fr.append({**friend, "quota": said.get("quota"), "added": int(time.time()), "last": None, "said": "added"})
        _save_friends(fr)
    return said


def drop(name):
    """Ask the friend's Loyd to delete your copies, then forget them (even if they can't be reached)."""
    with _lock:
        fr = friends()
        mine = [f for f in fr if f["name"].lower() == str(name).strip().lower()]
        if not mine:
            raise Refused(f"No friend called {name} in your backup circle.", 404)
        try:
            said = _call(mine[0]["address"], "copies", "DELETE", headers=_lend_h(mine[0]))
            note = f"{human(said.get('freed', 0))} deleted on their Loyd"
        except Refused as e:
            note = f"their Loyd wasn't told ({e}); ask them to run stop-lending"
        _save_friends([f for f in fr if f is not mine[0]])
    return note


def _sealed_now(keys):
    path = localbrain.db_path()
    if not path or not os.path.isfile(path):
        raise Refused("There is no memory file to back up (LOYD_BRAIN_DB).")
    folder = tempfile.mkdtemp(prefix="loyd-circle-", dir=os.path.dirname(os.path.abspath(path)))
    try:
        copy = brainfile.backup(path, "circle", folder=folder)      # checked, whole even mid-write
        con = brainfile._open_ro(copy)
        try:
            v = brainfile.version(con)
        finally:
            con.close()
        with open(copy, "rb") as f:
            return seal(f.read(), keys, version=v, extras={"friends": [
                {k: x[k] for k in ("name", "address", "code")} for x in friends()]})
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def push():
    """A fresh sealed copy to every friend. Returns [{name, ok, said}]. Never raises for one friend."""
    fr = friends()
    if not fr:
        raise Refused("Nobody lends you space yet. Ask a friend for a lend code, then `add`.")
    blob = _sealed_now(_keys_out(_my_keys()))
    out = []
    for f in fr:
        try:
            got = _call(f["address"], "copies", "PUT", blob,
                        {**_lend_h(f), "Content-Type": "application/octet-stream"}, timeout=300)
            f.update(last=int(time.time()), said="ok", quota=got.get("quota"), used=got.get("used"))
            out.append({"name": f["name"], "ok": True,
                        "said": f"sealed copy kept ({human(got['used'])} of {human(got['quota'])} used)"})
        except Refused as e:
            f["said"] = ("stopped lending you space" if e.status in (401, 404) else str(e))
            out.append({"name": f["name"], "ok": False, "said": f["said"]})
    with _lock:
        now = {x["name"]: x for x in fr}
        _save_friends([now.get(x["name"], x) for x in friends()])
    return out


def status():
    have_key = os.path.exists(_p("circle-key"))
    return {"started": have_key, "friends": [{k: f.get(k) for k in ("name", "address", "quota", "used", "last", "said")}
                                             for f in friends()],
            "lending": lending()}


def due(every_h=None):
    """Is a push due? Only with friends added, and the newest good copy older than the gap."""
    try:
        every_h = float(os.getenv("LOYD_CIRCLE_EVERY", "") or 24) if every_h is None else every_h
    except ValueError:
        every_h = 24
    fr = friends()
    if every_h <= 0 or not fr or not os.path.exists(_p("circle-key")):
        return False
    newest = max((f.get("last") or 0) for f in fr)
    return time.time() - newest >= every_h * 3600


def clock(log, every=3600):
    """The window's server runs this: push once a day by itself. A failed push is logged, not fatal."""
    while True:
        try:
            if due():
                for r in push():
                    log(f"Backup circle: {r['name']}: {r['said']}")
        except Exception as e:                          # noqa: BLE001 - a bad push must not stop the next
            log(f"Backup circle: {e}")
        time.sleep(every)


def fetch(address, code, which=None):
    """The newest (or a named) sealed copy from one friend, opened: (plain bytes, head). Needs
    only your recovery code and their address, so it works on a brand-new box."""
    k = keys_from(read_code(code))
    base = check_address(address)
    h = {"X-Circle-Owner": k["owner"], "X-Circle-Fetch": k["fetch"]}
    listed = _call(base, "copies", headers=h)["copies"]
    if not listed:
        raise Refused("That friend holds no copies for this recovery code.", 404)
    pick = next((c for c in listed if c["id"] == which), None) if which else listed[0]
    if pick is None:
        raise Refused("That friend has no copy by that name.", 404)
    blob = _call(base, f"copies/{pick['id']}", headers=h, timeout=300, raw=True)
    plain, head = open_sealed(blob, k)
    return plain, head


def restore(address, code, to=None):
    """Get your memory back from a friend. to=None: replaces this box's memory file (what is
    there is backed up first, by brainfile.restore). to=FILE: only writes the file there."""
    plain, head = fetch(address, code)
    where = to or localbrain.db_path()
    if not where:
        raise Refused("Say where to put it (--to FILE), or set LOYD_BRAIN_DB.")
    folder = tempfile.mkdtemp(prefix="loyd-circle-", dir=os.path.dirname(os.path.abspath(where)) or ".")
    try:
        got = os.path.join(folder, "brain.db")
        _write(got, plain)
        found = brainfile.check(got)
        if not found["ok"]:
            raise Refused(found["problem"])
        if to:
            if os.path.exists(to):
                raise Refused(f"{to} is already there; pick a new file name.")
            os.replace(got, to)
            done = {"counts": found["counts"], "version": found["version"], "backup": None}
        else:
            done = brainfile.restore(got, where)
            use_code(code)                              # this box now pushes as you again
            with _lock:                                 # and to the same friends, with their lend codes
                have = {f["name"].lower() for f in friends()}
                back = [{**f, "quota": None, "added": int(time.time()), "last": None, "said": "back from a restore"}
                        for f in head["extras"].get("friends", []) if f.get("name", "").lower() not in have]
                _save_friends(friends() + back)
            done["friends"] = [f["name"] for f in back]
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    done["made"] = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(head.get("at", 0)))
    return done


# ── the command line ─────────────────────────────────────────────────────────

USAGE = """Backup circle: sealed copies of your Loyd memory on friends' Loyds.

  You, backing up:
    start                          make your recovery code (shown ONCE: write it down)
    add NAME ADDRESS LEND-CODE     a friend who lends you space (their Loyd address)
    push                           send a fresh sealed copy to every friend now
    status                         your friends, when each last took a copy
    drop NAME                      have a friend delete your copies, and stop using them
    restore ADDRESS [--to FILE]    get your memory back (asks for your recovery code)

  You, lending space:
    lend NAME SIZE                 lend SIZE (like 200MB) to one person: gives a lend code
    lending                        who you lend to and how much they use
    stop-lending NAME              delete their copies now and end the lend
"""


def _ago(t):
    if not t:
        return "never"
    s = time.time() - t
    return f"{int(s // 60)} min ago" if s < 3600 else f"{s / 3600:.0f} h ago" if s < 172800 else f"{s / 86400:.0f} days ago"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    what, rest = (argv[0], argv[1:]) if argv else ("help", [])
    try:
        if what == "start" and not rest:
            code = start()
            print("Your recovery code (shown only this once):\n\n    " + code + "\n\n"
                  "Write it on paper and keep it away from this box. With it and any one friend's\n"
                  "address you can get your memory back on a new box. Without it nobody can, you included.")
        elif what == "add" and len(rest) == 3:
            said = add(*rest)
            print(f"{rest[0]} lends you {human(said['quota'])}. Run `push` to send the first copy.")
        elif what == "push" and not rest:
            for r in push():
                print(f"{'ok ' if r['ok'] else 'NO '} {r['name']}: {r['said']}")
        elif what == "status" and not rest:
            fr = friends()
            print("Recovery code: " + ("made" if os.path.exists(_p("circle-key")) else "not yet (run start)"))
            for f in fr:
                print(f"  {f['name']}: last copy {_ago(f.get('last'))}, {f.get('said') or ''}")
            if len(fr) == 1:
                print("  One friend is a start. Two means one can be away and you are still safe.")
            for x in lending():
                print(f"Lending {x['name']} {human(x['used'])} of {human(x['quota'])}, last copy {_ago(x['last'])}")
        elif what == "drop" and len(rest) == 1:
            print(f"{rest[0]} is out of your circle: {drop(rest[0])}.")
        elif what == "restore" and rest and rest[1:2] in ([], ["--to"]) and len(rest) in (1, 3):
            import getpass
            code = os.getenv("LOYD_CIRCLE_CODE") or getpass.getpass("Recovery code: ")
            done = restore(rest[0], code, rest[2] if len(rest) == 3 else None)
            counts = ", ".join(f"{n} {t}" for t, n in done["counts"].items())
            print(f"Memory from {done['made']} is back ({counts})."
                  + (f" What was here is in backups/{done['backup']}." if done.get("backup") else ""))
        elif what == "lend" and len(rest) == 2:
            token = lend(*rest)
            print(f"Lend code for {rest[0]} (shown only this once; send it to them privately):\n\n    {token}\n\n"
                  "They also need this Loyd's address (the one rooms use). They run:\n"
                  f"    circle add <your name> <this address> {token}")
        elif what == "lending" and not rest:
            for x in lending() or []:
                print(f"{x['name']}: {human(x['used'])} of {human(x['quota'])}, {x['copies']} copies, "
                      f"last {_ago(x['last'])}" + ("" if x["joined"] else " (hasn't connected yet)"))
            if not lends():
                print("You don't lend backup space to anyone.")
        elif what == "stop-lending" and len(rest) == 1:
            print(f"Stopped lending to {rest[0]}; {human(stop_lending(rest[0]))} deleted.")
        else:
            print(USAGE)
            return 0 if what in ("help", "-h", "--help") else 2
    except Refused as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
