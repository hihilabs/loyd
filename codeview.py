"""
The window's code view: browse a folder, read a file, see what changed since the last commit.

It only looks. Every request is one of the three fixed commands below, run on a machine open to
Loyd: this box, or another Loyd over MCP (then under that Loyd's own rules for our token). Files
that usually hold keys stay closed, and so do their changes. git's own safety check stays on: a
repository that belongs to another user shows its files but not its changes.
"""
import base64
import binascii
import gzip
import os
import re
import shlex
import signal
import subprocess
import time

import audit
import secretguard
import tools

SHOW = 200_000              # bytes of one file, or of one set of changes
MOST = 2000                 # names in one folder
ASKS = 24                   # calls to another Loyd for one answer (he allows 60 a minute)
WAIT_S = 20
SEP = "\x1e"
CLOSED = re.compile(r"""(?xi)
    (^|/)( \.env(?!\.(example|sample|template|dist)$)[^/]* | [^/]+\.env | \.netrc | \.pgpass | \.htpasswd | \.npmrc | \.pypirc
         | \.git-credentials | credentials(\.\w+)? | secrets?\.(json|ya?ml|toml|ini|txt)
         | [^/]+\.(pem|key|p12|pfx|kdbx|keystore|jks) )$
  | (^|/)\.(ssh|gnupg|aws)(/|$)
""")
GIT = "git --no-optional-locks -c core.fsmonitor=false -c core.quotepath=off"
DIFF = f"{GIT} diff --no-ext-diff --no-textconv --no-color --src-prefix=a/ --dst-prefix=b/"


class Cant(Exception):
    """Said to the person as it is."""


def closed(path):
    return bool(CLOSED.search(path) or secretguard.names_a_secret_place(path))


def _clean(path):
    path = str(path or "")
    if "\0" in path or "\n" in path or len(path) > 4000 or (path and not path.startswith("/")):
        raise Cant("That isn't a full path.")
    return os.path.normpath(path).replace("//", "/") if path else ""


# ── running it ───────────────────────────────────────────────────────────────

def _here(script, actor, about):
    t0 = time.time()
    proc, refusal = tools.shell_start(script)
    if refusal:
        raise Cant(refusal)
    try:
        raw, _ = proc.communicate(timeout=WAIT_S)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.wait()
        raise Cant("That folder took too long to read.")
    audit.record(actor, "code_view", {"path": about}, "ok", len(raw), time.time() - t0, False)
    return raw


_CUT = re.compile(r"\n\.\.\. \[\d+ chars omitted\] \.\.\.\n")


def _there(place, script, actor):
    """The same over MCP. Another Loyd trims long answers, so it comes zipped, in pieces as long
    as he lets through. gzip's own checksum catches a file that changed between two pieces."""
    got, size = "", getattr(place, "code_piece", 20000)
    for _ in range(ASKS):
        at = len(got) + 1
        text = place.call("run_shell", {"command": f"{script} | gzip -nc | base64 | tr -d '\\n' | cut -c {at}-{at + size - 1}"},
                          actor, False).strip()
        if re.match(r"(ERROR|DENIED|REFUSED|THROTTLED)\b", text):
            raise Cant(f"{place.name}: {text[:300]}")
        if text.startswith("(no output"):
            text = ""
        if _CUT.search(text):                           # longer than he lets through: now we know how long that is
            most = len(_CUT.sub("", text))
            if most >= size or most < 200:
                raise Cant(f"{place.name} lets too little through to show this.")
            size = place.code_piece = most
            continue
        if not re.fullmatch(r"[A-Za-z0-9+/=]*", text):
            raise Cant(f"{place.name} answered something I can't read.")
        got += text
        if len(text) < size:
            break
    else:
        raise Cant(f"That is too big to show from {place.name}.")
    try:
        return gzip.decompress(base64.b64decode(got, validate=True))
    except (OSError, EOFError, ValueError, binascii.Error):
        raise Cant("It changed while I was reading it. Try again.")


def _run(place, script, actor, about):
    script = f"{{ {script}; }} 2>/dev/null"
    raw = _here(script, actor, about) if place.kind == "local" else _there(place, script, actor)
    return raw


# ── the three questions ──────────────────────────────────────────────────────

def _cd(path):
    return f"cd -- {shlex.quote(path)}" if path else 'cd -- "$HOME"'


_REPO = (f"pwd -P; printf '\\036'; {GIT} rev-parse --show-toplevel; printf '\\036'; {GIT} rev-parse --show-prefix; printf '\\036'; "
         f"{GIT} symbolic-ref --short -q HEAD || {GIT} rev-parse --short HEAD; printf '\\036'; "
         f"{GIT} status --porcelain=v1 -z -- . | head -c {SHOW}; printf '\\036'; "
         "d=$PWD; while [ ! -e \"$d/.git\" ] && [ -n \"$d\" ]; do d=${d%/*}; done; [ -e \"$d/.git\" ] && printf y; printf '\\036'")


def _status(text, prefix):
    """git status -z -> [(path from this folder, what happened)]"""
    out, parts = [], iter(text.split("\0"))
    for p in parts:
        if len(p) < 4:
            continue
        xy, name = p[:2], p[3:]
        if "R" in xy or "C" in xy:
            next(parts, None)                           # where it came from
        what = "new" if xy == "??" or "A" in xy else "clash" if "U" in xy or xy in ("DD", "AA") else \
            "gone" if "D" in xy else "moved" if "R" in xy else "changed"
        out.append((name[len(prefix):] if name.startswith(prefix) else name, what))
    return out


def _repo(raw, path):
    parts = raw.decode("utf-8", "replace").split(SEP, 6)
    if len(parts) < 7:
        raise Cant(f"Can't open {path or 'the home folder'}: no such folder, or Loyd may not look in it.")
    top, root, prefix, branch, status, git, rest = parts
    top, root = top.rstrip("\n"), root.rstrip("\n")
    return {"path": top, "root": root, "branch": branch.strip(),
            # a repository git won't talk about: another user's
            "unread": bool(git and not root)}, _status(status, prefix.rstrip("\n")), rest


def folder(place, path, actor):
    path = _clean(path)
    raw = _run(place, f"{_cd(path)} && {{ {_REPO}; ls -1ApL | head -n {MOST + 1}; }}", actor, path)
    about, status, rest = _repo(raw, path)
    marks = {}
    for name, what in status:
        head, _, more = name.partition("/")
        marks[head] = "changed" if more or head in marks else what
    names = [n for n in rest.split("\n") if n and n != ".git/"]
    rows = [{"name": n.rstrip("/"), "dir": n.endswith("/"), "mark": marks.get(n.rstrip("/"), ""),
             "closed": closed(f"{about['path'].rstrip('/')}/{n.rstrip('/')}")} for n in names[:MOST]]
    rows.sort(key=lambda r: (not r["dir"], r["name"].lower()))
    return {**about, "rows": rows, "more": len(names) > MOST, "changed": len(status)}


def file(place, path, actor):
    path = _clean(path)
    no = Cant("Kept closed: this kind of file usually holds keys or passwords.")
    if not path or closed(path):
        raise no
    raw = _run(place, f"f=$(readlink -f -- {shlex.quote(path)}) && [ -f \"$f\" ] && printf '%s\\036' \"$f\" && "
                      f"wc -c < \"$f\" && printf '\\036' && head -c {SHOW} -- \"$f\"", actor, path)
    parts = raw.split(SEP.encode(), 2)
    if len(parts) < 3:
        raise Cant("Can't open that file: it is gone, or Loyd may not read it.")
    if closed(parts[0].decode("utf-8", "replace")):     # a link to one
        raise no
    size, body = int(parts[1]), parts[2]
    if b"\0" in body[:8000]:
        return {"path": path, "size": size, "text": None, "cut": False}
    return {"path": path, "size": size, "text": body.decode("utf-8", "replace"), "cut": size > len(body)}


def _names(part):
    """The file, or two when it moved, that one piece of a diff is about."""
    head = part.split("\n@@", 1)[0].split("\n")
    got = []
    for ln in head[1:]:
        for start in ("--- a/", "+++ b/", "rename from ", "rename to ", "copy from ", "copy to "):
            if ln.startswith(start):
                got.append(ln[len(start):].rstrip("\t"))
    if not got:                                         # empty, binary or mode only: "a/x b/x"
        both = head[0][len("diff --git "):]
        got = [both[len(both) // 2 + 1:].removeprefix("b/")]
    return [g.strip('"') for g in got]


def changes(place, path, actor):
    path = _clean(path)
    raw = _run(place, f"{_cd(path)} && {{ {_REPO}; {DIFF} HEAD -- . | head -c {SHOW}; }}", actor, path)
    about, status, diff = _repo(raw, path)
    if about["unread"]:
        raise Cant("This folder's repository belongs to another user, so git won't show its changes to Loyd.")
    if not about["root"]:
        raise Cant("This folder isn't in a git repository, so there is nothing to compare.")
    files = []
    for part in re.split(r"(?m)^(?=diff --git )", diff):
        if not part.startswith("diff --git "):
            continue
        names = _names(part)
        if any(closed("/" + n) for n in names):
            part = None
        files.append({"name": names[-1], "text": part,
                      "plus": len(re.findall(r"(?m)^\+(?!\+\+ )", part or "")), "minus": len(re.findall(r"(?m)^-(?!-- )", part or ""))})
    # a new file git doesn't know yet has no diff: it is opened like any other
    new = [n for n, what in status if what == "new" and not any(f["name"].endswith(n) for f in files)]
    return {**about, "files": files, "new": new[:MOST], "cut": len(diff.encode()) >= SHOW}
