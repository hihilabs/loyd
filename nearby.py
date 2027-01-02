"""
Loyds near this one (2027-01-02), for the phone's Add a Loyd page.

binsky, on that page: "If it's my loyd buttons to hot load available, or it should show
available loyds to request connection with for resources." Until now it was an address box
and a code box, so you had to know an address by heart.

How a Loyd is found. Loyds reach each other over Tailscale, and Tailscale already knows every
machine on your account and every machine a friend shared with you. So this Loyd asks the
Tailscale on its own computer for that list, then knocks on each machine that is switched on
to see whether a Loyd answers there (GET /api/app, which any Loyd answers without a sign-in).
Nothing is asked of Tailscale's website and no key is needed.

  * The window runs in a container and Tailscale runs on the computer, so the list comes
    through the helper on the computer (deploy/desktop/hihi-helpers, {"op":"tailnet"}), which
    hands over names and addresses only. A Loyd run straight on the computer asks the
    `tailscale` program itself. With neither, this Loyd lists only itself and the friends in
    its backup circle, and says so.
  * "yours" is a machine on your own Tailscale account (or one of your tagged machines).
    Anything else (a machine shared with you, a machine of someone else on your tailnet) is
    somebody else's: the phone may ask to connect and its owner says yes or no (boards.ask).
  * Only the people who run this Loyd are told (boards.nearby_): a guest in a room never
    learns what else is on the owner's network. A hosted copy tells nothing about its host
    unless it is the host owner's own copy (LOYD_HOSTED_HELPERS=on).
  * Knocking: each machine that is on, on a few ports, 2.5 s each, all at once. The answer is
    kept for 2 minutes, and a forced fresh look is at most one every 10 s.

Env:  LOYD_NEARBY_PORTS (8849,443) where to knock, besides this Loyd's own port
      LOYD_NEARBY=off           list only this Loyd
Stdlib only.
"""
import concurrent.futures
import json
import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
from urllib.parse import urlsplit

KEEP_S = 120
FRESH_S = 10
KNOCK_S = 2.5
MOST_MACHINES = 60
_lock = threading.Lock()
_kept = {"at": 0.0, "value": None}


def _on(name):
    return os.getenv(name, "").strip().lower() in ("on", "1", "true", "yes")


def _state_file(name):
    import circle
    return os.path.join(circle.state_dir(), name)          # beside the memory file, like gui-places.json


def own_url():
    """The address phones use for this Loyd (Phone saves it), or None."""
    try:
        with open(_state_file("gui-url.json"), encoding="utf-8") as f:
            url = json.load(f).get("url")
        return url.rstrip("/") + "/" if url else None
    except (OSError, ValueError, AttributeError):
        return None


# ── what Tailscale on this computer knows ────────────────────────────────────

NODE_KEYS = ("HostName", "DNSName", "UserID", "TailscaleIPs", "Online", "Tags", "ShareeNode")


def slim(status):
    """`tailscale status --json`, cut down to what is needed here: names, addresses, whose."""
    def node(n):
        return {k: n.get(k) for k in NODE_KEYS if n.get(k) is not None}
    if not isinstance(status, dict) or not isinstance(status.get("Self"), dict):
        return None
    users = status.get("User") or {}
    return {"Self": node(status["Self"]),
            "Peer": [node(p) for p in (status.get("Peer") or {}).values() if isinstance(p, dict)],
            "User": {str(k): {"LoginName": u.get("LoginName", ""), "DisplayName": u.get("DisplayName", "")}
                     for k, u in users.items() if isinstance(u, dict)}}


def _from_helper():
    path = os.getenv("LOYD_GUI_HELPERS", "")
    if not path:
        return None
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(6)
    try:
        s.connect(path)
        s.sendall(b'{"op":"tailnet"}\n')
        with s.makefile("rb") as f:
            got = json.loads(f.readline(2_000_000) or b"{}")
        return got.get("tailnet") if isinstance(got, dict) else None
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def _from_program():
    program = shutil.which("tailscale")
    if not program:
        return None
    try:
        out = subprocess.run([program, "status", "--json"], capture_output=True, timeout=6, check=True).stdout
        return slim(json.loads(out))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def tailnet():
    """The slimmed status, or None when this Loyd can't see Tailscale."""
    import tools
    if os.getenv("LOYD_NEARBY", "").strip().lower() in ("off", "0", "no", "false"):
        return None
    if tools.HOSTED and not _on("LOYD_HOSTED_HELPERS"):
        return None
    got = _from_helper() or _from_program()
    return got if isinstance(got, dict) and isinstance(got.get("Self"), dict) else None


def _suffix(dns):
    """The tailnet a name is in: everything after the machine's own label."""
    return dns.rstrip(".").partition(".")[2].lower()


def machines(status):
    """Every machine that is on, this one first: {dns, ip, short, mine, owner}."""
    me = status["Self"]
    users = status.get("User") or {}
    home = _suffix(me.get("DNSName") or "")
    out = []
    for n in [me] + list(status.get("Peer") or []):
        dns = (n.get("DNSName") or "").rstrip(".").lower()
        if not dns or n.get("ShareeNode") or (n is not me and not n.get("Online")):
            continue                                    # a friend's device we shared to can't be called from here
        ips = [i for i in (n.get("TailscaleIPs") or []) if isinstance(i, str) and ":" not in i]
        same_net = _suffix(dns) == home
        mine = same_net and (n.get("UserID") == me.get("UserID") or bool(n.get("Tags")))
        who = users.get(str(n.get("UserID")), {})
        out.append({"dns": dns, "ip": ips[0] if ips else "", "short": dns.partition(".")[0], "mine": mine,
                    "owner": "" if mine else (who.get("DisplayName") or who.get("LoginName") or "")[:60]})
    return out[:MOST_MACHINES]


# ── knocking ─────────────────────────────────────────────────────────────────

def ports(own=None):
    out = []
    for p in os.getenv("LOYD_NEARBY_PORTS", "8849,443").split(","):
        if p.strip().isdigit() and 0 < int(p) < 65536 and int(p) not in out:
            out.append(int(p))
    try:
        mine = urlsplit(own or "").port or (443 if own else None)
    except ValueError:
        mine = None
    if mine and mine not in out:
        out.append(mine)
    return out[:6]


def knock(dns, ip, port, timeout=KNOCK_S):
    """What a Loyd at https://dns:port says about itself, or None. The call goes to the Tailscale
    address with the name only inside TLS, so it works where the container can't look ts.net names up;
    the certificate is still checked against the name."""
    try:
        raw = socket.create_connection((ip or dns, port), timeout=timeout)
    except OSError:
        return None
    try:
        with ssl.create_default_context().wrap_socket(raw, server_hostname=dns) as s:
            s.settimeout(timeout)
            host = dns if port == 443 else f"{dns}:{port}"
            s.sendall(f"GET /api/app HTTP/1.1\r\nHost: {host}\r\nAccept: application/json\r\n"
                      f"User-Agent: Loyd\r\nConnection: close\r\n\r\n".encode())
            got = b""
            while len(got) < 65536:
                piece = s.recv(8192)
                if not piece:
                    break
                got += piece
    except (OSError, ssl.SSLError, ValueError):
        return None
    finally:
        raw.close()
    head, _, body = got.partition(b"\r\n\r\n")
    if not head.startswith(b"HTTP/1.1 200") and not head.startswith(b"HTTP/1.0 200"):
        return None
    if b"chunked" in head.lower():                     # one small chunk: the size line, then the JSON
        body = body.partition(b"\r\n")[2].rpartition(b"\r\n0")[0] or body
    try:
        said = json.loads(body.decode("utf-8", "replace").strip())
    except ValueError:
        return None
    if not isinstance(said, dict) or "app" not in said:
        return None                                     # something else answers on that port
    return {"asks": said.get("asks") is True, "signin": said.get("tailscale") is True}


def _address(dns, port):
    return f"https://{dns}/" if port == 443 else f"https://{dns}:{port}/"


def look(status, own=None, knocker=None):
    """Every Loyd found on the machines Tailscale lists."""
    knocker = knocker or knock
    todo = [(m, p) for m in machines(status) for p in ports(own)]
    found = []
    if not todo:
        return found
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(24, len(todo))) as pool:
        for (m, port), said in zip(todo, pool.map(lambda mp: knocker(mp[0]["dns"], mp[0]["ip"], mp[1]), todo)):
            if said is None:
                continue
            found.append({"address": _address(m["dns"], port), "name": m["short"], "mine": m["mine"],
                          "owner": m["owner"], "asks": said["asks"], "signin": said["signin"]})
    # Several Loyds on one machine (hosted copies): the port tells them apart.
    seen = {}
    for f in found:
        seen.setdefault(f["name"], []).append(f)
    for same in seen.values():
        if len(same) > 1:
            for f in same:
                f["name"] += ":" + str(urlsplit(f["address"]).port or 443)
    return found


def _circle_friends():
    """Friends in the backup circle: Loyds whose address this one was given by hand."""
    try:
        import circle
        out = []
        for fr in circle.friends():
            u = urlsplit(str(fr.get("address") or ""))
            if u.scheme == "https" and u.hostname:
                out.append({"address": f"https://{u.netloc}/", "name": u.hostname.partition(".")[0], "mine": False,
                            "owner": str(fr.get("name") or "")[:60], "asks": False, "signin": False, "circle": True})
        return out
    except Exception:
        return []


def found(fresh=False):
    """What the phone is told: {"loyds": [...], "tailscale": could this Loyd see Tailscale at all}."""
    now = time.time()
    with _lock:
        old = _kept["value"]
        if old is not None and now - _kept["at"] < (FRESH_S if fresh else KEEP_S):
            return old
    own = own_url()
    status = tailnet()
    loyds = look(status, own) if status else []
    if own and not any(f["address"] == own for f in loyds):
        host = urlsplit(own).hostname or ""
        loyds.insert(0, {"address": own, "name": host.partition(".")[0], "mine": True, "owner": "",
                         "asks": True, "signin": False})
    for f in loyds:
        f["here"] = f["address"] == own
    have = {f["address"] for f in loyds}
    loyds += [f for f in _circle_friends() if f["address"] not in have]
    loyds.sort(key=lambda f: (not f["here"], not f["mine"], f["name"]))
    value = {"loyds": loyds, "tailscale": status is not None}
    with _lock:
        _kept.update(at=time.time(), value=value)
    return value
