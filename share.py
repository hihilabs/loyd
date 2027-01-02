#!/usr/bin/env python3
"""
A read-only copy of chosen projects, to hand to someone else for an audit (2026-12-28).

The other person gets one file and opens it in a browser. Nothing on this box answers
them: no port, no token, no model, no shell, no disk. It is a copy taken at one moment,
so it does not follow later changes.

    python3 share.py --list
    python3 share.py --projects 2,5 --out audit.html
    python3 share.py --projects 2 --activity --details > audit.html

- Only the projects named are written. There is no "all".
- --activity adds the tool log: when, who, which tool, how it went. The log is Loyd's, not
  one project's, so it covers everything he ran. --details adds the commands and arguments.
- Text that looks like a secret is removed. That is a safety net: read the file before
  you send it.
- --out ending .json writes the same data without the page.
- The SHA-256 printed at the end lets the reader check the file arrived unchanged.

It reads Loyd's own memory (LOYD_BRAIN_DB). A box that shares Hi Hi's memory
(LOYD_BRAIN_CMD) keeps its records there, and they are never copied from here.
Stdlib only.
"""
import argparse
import hashlib
import html
import json
import os
import pathlib
import re
import sqlite3
import sys
import time

import audit
import localbrain

FORMAT = "loyd-share/1"
REMOVED = "[removed: looked like a secret]"
_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")
_SECRET = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:sk|pk|rk|hll)[-_]|gh[pousr]_|github_pat_|glpat-|xox[abprs]-)[-_A-Za-z0-9]{12,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"
    r"|(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"
    r"|\b[A-Fa-f0-9]{32,}\b"
    r"|(?:password|passwd|secret|token|api[_ -]?key)[\"']?\s*[:=]\s*[\"']?[^\s\"']{6,}", re.I)
_SECRET_NAME = re.compile(r"TOKEN|KEY|SECRET|PASSW", re.I)


def _own_secrets(env=None):
    """The exact secrets this box was given, so they go whatever they look like."""
    env = os.environ if env is None else env
    found = set()
    for name, value in env.items():
        if not _SECRET_NAME.search(name):
            continue
        parts = [value]
        if name == "LOYD_MCP_TOKENS":                      # name:role:token, comma separated
            parts = [entry.split(":")[-1] for entry in value.split(",")]
        found.update(p.strip() for p in parts if len(p.strip()) >= 8 and not os.path.exists(p.strip()))
    return sorted(found, key=len, reverse=True)


class Cleaner:
    def __init__(self, env=None):
        self.own = _own_secrets(env)
        self.removed = 0

    def __call__(self, value):
        if isinstance(value, dict):
            return {self(k): self(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self(v) for v in value]
        if not isinstance(value, str):
            return value
        if _KEY_BLOCK.search(value):                       # the key itself has no marker: drop it all
            self.removed += 1
            return REMOVED
        for secret in self.own:
            if secret in value:
                self.removed += value.count(secret)
                value = value.replace(secret, REMOVED)
        value, n = _SECRET.subn(REMOVED, value)
        self.removed += n
        return value


def _open_brain():
    """Read-only, so a share can never change or create Loyd's memory."""
    path = localbrain.db_path()
    if not path or not os.path.isfile(path):
        raise SystemExit("No memory of his own to share: LOYD_BRAIN_DB is unset or the file isn't there.")
    con = sqlite3.connect(pathlib.Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _day(t):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(t or 0))


def _has(con, table, column):
    return any(r[1] == column for r in con.execute(f"PRAGMA table_info({table})"))


def _rows(con, sql, args=()):
    out = []
    for row in con.execute(sql, args):
        d = dict(row)
        for k in ("created", "updated"):
            if k in d:
                d[k] = _day(d[k])
        d.pop("project_id", None)
        out.append(d)
    return out


def read_projects(ids):
    con = _open_brain()
    try:
        out = []
        for pid in ids:
            found = _rows(con, "SELECT * FROM projects WHERE id=?", (pid,))
            if not found:
                raise SystemExit(f"No project {pid}. --list shows the ids.")
            project = found[0]
            for table in ("memories", "notes", "tasks", "handoffs", "gaps"):
                binned = " AND trashed IS NULL" if table == "notes" and _has(con, "notes", "trashed") else ""
                project[table] = _rows(con, f"SELECT * FROM {table} WHERE project_id=?{binned} ORDER BY id", (pid,))
            out.append(project)
        return out
    finally:
        con.close()


def read_activity(days, details):
    path = audit._path()
    if not path:
        return []
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    keep = ["ts", "actor", "tool", "outcome", "readonly", "ms"] + (["args", "crumb"] if details else [])
    out = []
    for name in (path + ".1", path):                       # the rotated file first: oldest first
        try:
            f = open(name, errors="replace")
        except FileNotFoundError:
            continue
        with f:
            for line in f:
                try:
                    rec = json.loads(line)
                    if rec.get("ts", "")[:10] >= since:
                        out.append({k: rec[k] for k in keep if k in rec})
                except (ValueError, AttributeError, TypeError):
                    continue
    return out


def build(ids, activity=False, details=False, days=30, env=None):
    """Returns (the data to share, how many secrets were removed)."""
    data = {"format": FORMAT, "made": _day(time.time()), "projects": read_projects(ids)}
    if activity:
        data["activity_days"] = days
        data["activity"] = read_activity(days, details)
    clean = Cleaner(env)
    return clean(data), clean.removed


# ── the page ─────────────────────────────────────────────────────────────────

_STYLE = """body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}
.text{white-space:pre-wrap;overflow-wrap:anywhere}small{opacity:.65}.stop{border-left:4px solid #c22;padding-left:.6rem}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #8886;padding:2px 6px;text-align:left;
vertical-align:top;overflow-wrap:anywhere}
@media(prefers-color-scheme:dark){body{background:#151515;color:#ddd}}"""


def _e(v):
    return html.escape("" if v is None else str(v))


def _entry(title, meta, body, cls=""):
    return (f'<div class="{cls}"><h4>{_e(title)} <small>{_e(meta)}</small></h4>'
            f'<div class="text">{_e(body)}</div></div>')


def _project_html(p):
    out = [f'<h2>{_e(p["name"])} <small>project {_e(p["id"])}, {_e(p["status"])}</small></h2>',
           f'<div class="text">{_e(p["description"])}</div>', "<h3>Memory</h3>"]
    stops = sorted(p["memories"], key=lambda m: not m["title"].upper().startswith("STOP"))
    out += [_entry(m["title"], f'{m["updated"]} {m["source"]}', m["content"],
                   "stop" if m["title"].upper().startswith("STOP") else "") for m in stops] or ["<p>None.</p>"]
    out.append("<h3>Tasks</h3>")
    out += [_entry(t["title"], f'{t["status"]}, {t["priority"]}, {t["updated"]}', t["description"])
            for t in p["tasks"]] or ["<p>None.</p>"]
    out.append("<h3>Handoffs</h3>")
    out += [_entry(h["title"], f'{h["created"]} {h["agent"]} {h["status"]}',
                   "\n".join(f"{k}: {h[k]}" for k in ("did", "state", "next") if h[k]))
            for h in p["handoffs"]] or ["<p>None.</p>"]
    out.append("<h3>Notes</h3>")
    out += [_entry(n.get("title") or n["author"] or "note", n["created"], n["text"]) for n in p["notes"]] or ["<p>None.</p>"]
    out.append("<h3>Gaps</h3>")
    out += [_entry(g["title"], f'{g["status"]}, {g["created"]}', g["detail"]) for g in p["gaps"]] or ["<p>None.</p>"]
    return "\n".join(out)


def _activity_html(data):
    rows = data["activity"]
    cols = [c for c in ("ts", "actor", "tool", "outcome", "readonly", "ms", "args", "crumb")
            if any(c in r for r in rows)]
    head = "".join(f"<th>{c}</th>" for c in cols)
    body = "".join("<tr>" + "".join(
        "<td>" + _e(json.dumps(r[c]) if isinstance(r.get(c), (dict, list)) else r.get(c)) + "</td>"
        for c in cols) + "</tr>" for r in reversed(rows))
    return (f'<h2>Tool activity <small>last {_e(data["activity_days"])} days, {len(rows)} calls, newest first, '
            f"all of this Loyd</small></h2><table><tr>{head}</tr>{body}</table>")


def render(data):
    blob = json.dumps(data).replace("<", "\\u003c")
    parts = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
             "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             f"<title>Loyd audit copy</title><style>{_STYLE}</style></head><body>",
             f'<h1>Loyd audit copy</h1><p>Read-only copy made {_e(data["made"])}. It does not update, and it '
             "holds only what its owner chose to include.</p>"]
    parts += [_project_html(p) for p in data["projects"]]
    if "activity" in data:
        parts.append(_activity_html(data))
    parts.append(f'<script type="application/json" id="loyd-share">{blob}</script></body></html>\n')
    return "\n".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Make a read-only copy of Loyd projects for someone else")
    ap.add_argument("--list", action="store_true", help="show the projects and their ids")
    ap.add_argument("--projects", help="comma-separated project ids; only these are included")
    ap.add_argument("--activity", action="store_true", help="add the tool log")
    ap.add_argument("--details", action="store_true", help="with --activity: add commands and arguments")
    ap.add_argument("--days", type=int, default=30, help="how far back the tool log goes (default 30)")
    ap.add_argument("--out", help="file to write (default: standard output)")
    a = ap.parse_args(argv)
    if os.getenv("LOYD_BRAIN_CMD", "").strip():
        print("Note: this Loyd uses Hi Hi's memory. Only his own file on this box is read, "
              "which may be old or empty.", file=sys.stderr)
    if a.list:
        con = _open_brain()
        try:
            for p in _rows(con, "SELECT id, name, status FROM projects ORDER BY id"):
                print(f'{p["id"]:>4}  {p["name"]}  ({p["status"]})')
        finally:
            con.close()
        return 0
    try:
        ids = list(dict.fromkeys(int(p) for p in (a.projects or "").split(",") if p.strip()))
    except ValueError:
        ap.error("--projects takes ids like 2,5")
    if not ids:
        ap.error("name the projects with --projects (--list shows the ids)")
    if a.details and not a.activity:
        ap.error("--details goes with --activity")
    data, removed = build(ids, a.activity, a.details, a.days)
    as_json = bool(a.out) and a.out.lower().endswith(".json")
    raw = (json.dumps(data, indent=1) + "\n" if as_json else render(data)).encode()
    if a.out:
        with open(a.out, "wb") as f:
            f.write(raw)
    else:
        sys.stdout.buffer.write(raw)
        sys.stdout.flush()
    print(f"{len(ids)} project(s), {len(raw)} bytes. Removed {removed} thing(s) that looked like secrets.\n"
          "Read it before you send it.\n"
          f"SHA-256: {hashlib.sha256(raw).hexdigest()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
