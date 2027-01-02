"""
The Tailscale handshake for room invites (2027-01-02). binsky, about the first friend he invited,
who has a Tailscale of his own: "I'll add you to those boxes. Just need the wizard to hand shake
for me."

A friend's room link is this Loyd's Tailscale address, so it opens only once this machine is
shared with the friend's Tailscale account. Sharing adds one machine to the account they already
have: they stay signed in to their own Tailscale and nothing else of theirs changes. Until now the
owner made a share link by hand in Tailscale's admin page and pasted it into the invite.

With a Tailscale key kept here, Loyd does that part: one share link per invite, used once, and it
can say when the friend has accepted it.

  key       what the owner pastes once, in the window. Either an OAuth client secret
            (tskey-client-..., scopes "devices:core:read" and "device_invites", does not expire)
            or an API access token (tskey-api-..., everything, 90 days at most).
  device    this machine in the owner's Tailscale, found by the address this Loyd is opened at.
  link      POST /device/{id}/device-invites: a share invite for one person, tied here to the room
            invite it went out with, so taking the room invite back takes an unused share link back.

Rules, the same as for any other key on this box:
  * the key stays here (gui-tailscale.json beside the memory, 0600) and goes only to Tailscale;
  * only an operator connects it, and only someone this Loyd's owner signed in makes a link with
    it: never a guest who came in by an invite;
  * Tailscale's API is free on every plan. Nothing here is metered.

What this does not do: change Tailscale's access rules. With Tailscale's default rules a friend a
machine is shared with reaches every port on it, not only Loyd. RULE below is the text that narrows
that, shown to the owner; putting it in is theirs.

Stdlib only. API is a module attribute so the tests can point it at a stand-in.
"""
import json
import os
import re
import secrets
import threading
import time
import urllib.parse

import localbrain
from services import Trouble, _call

API = "https://api.tailscale.com/api/v2"
FILE = "gui-tailscale.json"
KEEP_DAYS = 31                   # Tailscale drops an unused share link after 30 days
FRESH_S = 30                     # how long "has the friend accepted?" is believed before asking again
ADMIN = "https://login.tailscale.com/admin"

_lock = threading.RLock()
_access = {}                     # an OAuth client's short-lived access token: {secret: (token, until)}


# ── kept beside the memory file ──────────────────────────────────────────────

def _path():
    db = localbrain.db_path()
    return os.path.join(os.path.dirname(os.path.abspath(db)) if db else os.path.expanduser("~/.loyd"), FILE)


def _load():
    try:
        with open(_path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _save(value):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{secrets.token_hex(4)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f, indent=1)
    os.replace(tmp, path)


# ── talking to Tailscale ─────────────────────────────────────────────────────

def _bearer(key):
    """What goes in Authorization: the API token itself, or an access token an OAuth client's secret buys."""
    if not key.startswith("tskey-client-"):
        return key
    with _lock:
        token, until = _access.get(key, ("", 0))
        if token and until - 60 > time.time():
            return token
    # tskey-client-<client id>-<secret>: the id is in the secret
    client = key[len("tskey-client-"):].split("-")[0]
    got = _call(API + "/oauth/token", "POST", form={"client_id": client, "client_secret": key,
                                                    "grant_type": "client_credentials"}, what="Tailscale")
    token = got.get("access_token") if isinstance(got, dict) else None
    if not token:
        raise Trouble("Tailscale didn't give that OAuth client a token. Check the secret was copied whole.")
    with _lock:
        _access[key] = (token, time.time() + float(got.get("expires_in") or 3600))
    return token


def _ask(key, method, path, body=None):
    return _call(API + path, method, body, {"Authorization": "Bearer " + _bearer(key)}, what="Tailscale")


def _host(address):
    """tokyo7.tail1234.ts.net out of https://tokyo7.tail1234.ts.net:8931/ (or out of a bare host)."""
    a = (address or "").strip().lower()
    host = urllib.parse.urlsplit(a if "//" in a else "//" + a).hostname or ""
    return host.rstrip(".")


def _machines(key):
    """This Tailscale's own machines (not ones shared in to it): [{"id", "name"}]."""
    got = _ask(key, "GET", "/tailnet/-/devices")
    out = []
    for d in (got.get("devices") or []) if isinstance(got, dict) else []:
        if d.get("isExternal"):
            continue
        did, name = d.get("nodeId") or d.get("id"), str(d.get("name") or d.get("hostname") or "").rstrip(".").lower()
        if did and name:
            out.append({"id": str(did), "name": name, "ips": [str(a) for a in d.get("addresses") or []]})
    return sorted(out, key=lambda m: m["name"])


class Which(Trouble):
    """The key works, but this Loyd can't tell which machine it is on: the person picks one."""

    def __init__(self, machines):
        super().__init__("Which machine is this Loyd on?")
        self.machines = machines


def connect(key, address, by, pick=""):
    """Keeps the key once Tailscale has taken it and this machine is found in that Tailscale."""
    key = "".join(str(key or "").split())
    if not re.fullmatch(r"tskey-(api|client)-[\w-]{10,200}", key):
        raise Trouble("That doesn't look like a Tailscale key. It starts with tskey-client- (an OAuth client's "
                      "secret) or tskey-api- (an API access token).", code=400)
    try:
        machines = _machines(key)
    except Trouble as e:
        if e.signed_out:
            raise Trouble("Tailscale refused that key. Check it was copied whole" +
                          (", and that the OAuth client has the Devices: Core (read) scope."
                           if key.startswith("tskey-client-") else " and hasn't expired."), code=e.code)
        raise
    want, host = _host(pick), _host(address)
    found = [m for m in machines if want and m["name"] == want] or \
            [m for m in machines if not want and host and (m["name"] == host or host in m["ips"])]
    if len(found) != 1:
        if not machines:
            raise Trouble("That key works, but its Tailscale has no machines of its own. Is it the Tailscale this Loyd is on?")
        raise Which([m["name"] for m in machines])
    with _lock:
        ip = next((a for a in found[0]["ips"] if "." in a), "")
        _save({"key": key, "device": {"id": found[0]["id"], "name": found[0]["name"], "ip": ip}, "by": by,
               "at": time.time(), "links": {}})
    return public(address)


def forget():
    with _lock:
        try:
            os.remove(_path())
        except OSError:
            pass
        _access.clear()
    return public()


def on():
    s = _load()
    return bool(s.get("key") and (s.get("device") or {}).get("id"))


def public(address=""):
    """What a page may know: never the key. address is where this Loyd is opened, for the port in the rule."""
    s = _load()
    if not (s.get("key") and (s.get("device") or {}).get("id")):
        return {"on": False, "admin": ADMIN}
    return {"on": True, "device": s["device"]["name"], "by": s.get("by") or "", "since": s.get("at"),
            "kind": "oauth" if s["key"].startswith("tskey-client-") else "token", "admin": ADMIN,
            "rule": rule(s["device"].get("ip") or s["device"]["name"], address)}


def rule(machine, address=""):
    """The grant that lets shared friends reach Loyd's own port on this machine, as text for Tailscale's
    access rules. It narrows nothing by itself: the rule that lets everyone reach everything has to go too."""
    try:
        port = urllib.parse.urlsplit(address if "//" in (address or "") else "//" + (address or "")).port
    except ValueError:
        port = None
    return json.dumps({"src": ["autogroup:shared"], "dst": [machine], "ip": [f"tcp:{port or 443}"]})


def _prune(s):
    old = time.time() - KEEP_DAYS * 86400
    s["links"] = {k: v for k, v in (s.get("links") or {}).items() if v.get("made", 0) >= old}


def link(invite, board):
    """The share link that goes out with one room invite. Asked twice, the same link comes back."""
    with _lock:
        s = _load()
        if not (s.get("key") and (s.get("device") or {}).get("id")):
            raise Trouble("Tailscale isn't connected on this Loyd.", code=404)
        had = (s.get("links") or {}).get(invite)
        if had:
            return had["url"]
        try:
            got = _ask(s["key"], "POST", f"/device/{urllib.parse.quote(s['device']['id'], safe='')}/device-invites",
                       [{"multiUse": False, "allowExitNode": False}])
        except Trouble as e:
            if e.code == 403:
                raise Trouble("Tailscale wouldn't let this key share the machine (403). An OAuth client needs the "
                              "Device Invites scope; if it has it, use an API access token instead.", code=403)
            if e.code == 404:
                raise Trouble(f"Tailscale no longer has {s['device']['name']}. Connect Tailscale again.", code=404)
            raise
        made = got[0] if isinstance(got, list) and got else got if isinstance(got, dict) else {}
        url = str(made.get("inviteUrl") or "")
        if not url.startswith("https://"):
            raise Trouble("Tailscale answered without a share link.")
        s = _load()                                     # the key may have been changed while we asked
        if not on():
            raise Trouble("Tailscale isn't connected on this Loyd.", code=404)
        _prune(s)
        s["links"][invite] = {"id": str(made.get("id") or ""), "url": url, "board": board, "made": time.time(),
                              "by": "", "asked": 0}
        _save(s)
        return url


def shares(board):
    """{room invite: {"state": "waiting" | "accepted", "by": their Tailscale login}} for one room."""
    with _lock:
        s = _load()
        mine = {k: v for k, v in (s.get("links") or {}).items() if v.get("board") == board}
        if not mine or not s.get("key"):
            return {}
        changed = False
        for v in mine.values():
            if v.get("by") or not v.get("id") or time.time() - v.get("asked", 0) < FRESH_S:
                continue
            v["asked"], changed = time.time(), True
            try:
                got = _ask(s["key"], "GET", "/device-invites/" + urllib.parse.quote(v["id"], safe=""))
            except Trouble:
                continue                                # Tailscale is away: say what was last known
            if isinstance(got, dict) and got.get("accepted"):
                v["by"] = str((got.get("acceptedBy") or {}).get("loginName") or "someone")[:120]
        if changed:
            _save(s)
        return {k: {"state": "accepted" if v.get("by") else "waiting", "by": v.get("by") or ""} for k, v in mine.items()}


def take_back(invite):
    """A room invite was taken back: a share link nobody used goes with it. One a friend has accepted
    stays, since they may be in other rooms here; unsharing a machine is done in Tailscale."""
    with _lock:
        s = _load()
        v = (s.get("links") or {}).pop(invite, None)
        if v is None:
            return
        _save(s)
        if v.get("by") or not v.get("id") or not s.get("key"):
            return
        try:
            _ask(s["key"], "DELETE", "/device-invites/" + urllib.parse.quote(v["id"], safe=""))
        except Trouble:
            pass                                        # it runs out on its own
