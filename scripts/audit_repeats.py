#!/usr/bin/env python3
"""What does Loyd do over and over? Reads the audit log (crate labels, stage 2).

    python3 scripts/audit_repeats.py                      # the log LOYD_AUDIT_LOG points at
    python3 scripts/audit_repeats.py --file audit.jsonl --window 10 --top 10
    python3 scripts/audit_repeats.py --json

It reports, from the log alone:
  repeats     calls that the same actor already made, with the same tool and the same
              arguments, less than --window minutes earlier. This is the before/after
              number for anything meant to stop Loyd looking twice.
  waiting     how many of those are just waiting on a job (job_output, a bare `sleep`).
              They are counted apart: polling is not looking twice.
  notes       for search_kb lines that carry a breadcrumb (written since stage 2): which
              notes get found, and which searches found nothing. A search that finds
              nothing is a note nobody has written yet.
Read-only: it opens the log and prints. It prints tool arguments (cut to 100 characters),
so run it where the log lives and treat the output like the log. Stdlib only.
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import audit  # noqa: E402
from loyd_core import _call_key  # noqa: E402

NO_MATCH = "no match"
_SLEEP = re.compile(r"^\s*sleep\s+[0-9.]+\s*$")


def read(path):
    out = []
    with open(path, errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("tool"):
                out.append(rec)
    return out


def _when(ts):
    try:
        return time.mktime(time.strptime((ts or "")[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def is_waiting(rec):
    """Polling a background job, not looking something up again."""
    if rec.get("tool") == "job_output":
        return True
    cmd = (rec.get("args") or {}).get("command")
    return rec.get("tool") == "run_shell" and isinstance(cmd, str) and bool(_SLEEP.match(cmd))


def show(rec):
    args = ", ".join(f"{k}={v!r}" for k, v in (rec.get("args") or {}).items())
    return f"{rec.get('tool')}({args[:100] + '…' if len(args) > 100 else args})"


def analyse(recs, window_min=10, top=10):
    last, repeats, waiting = {}, Counter(), 0
    shown = {}
    for r in recs:
        t = _when(r.get("ts"))
        key = (r.get("actor"), _call_key(r.get("tool"), r.get("args") if isinstance(r.get("args"), dict) else {}))
        prev = last.get(key)
        if t is not None and prev is not None and 0 <= t - prev <= window_min * 60:
            if is_waiting(r):
                waiting += 1
            else:
                repeats[key] += 1
                shown[key] = show(r)
        if t is not None:
            last[key] = t
    searches = [r for r in recs if r.get("tool") == "search_kb"]
    labelled = [r for r in searches if r.get("crumb")]
    empty = Counter(str((r.get("args") or {}).get("query", "")) for r in labelled if r["crumb"] == NO_MATCH)
    found = Counter()
    for r in labelled:
        if r["crumb"] != NO_MATCH:
            found[r["crumb"].split(" | ")[0].split(" › ")[0]] += 1       # the note of the best hit
    n = len(recs)
    total = sum(repeats.values())
    return {
        "calls": n, "first": recs[0].get("ts") if recs else None, "last": recs[-1].get("ts") if recs else None,
        "actors": len({r.get("actor") for r in recs}), "window_min": window_min,
        "repeats": total, "repeat_share": round(total / n, 3) if n else 0.0, "waiting": waiting,
        "top_repeats": [{"call": shown[k], "actor": k[0], "times": c} for k, c in repeats.most_common(top)],
        "tools": Counter(r.get("tool") for r in recs).most_common(top),
        "searches": len(searches), "searches_labelled": len(labelled),
        "searches_empty": sum(empty.values()), "empty_queries": empty.most_common(top),
        "notes_found": found.most_common(top),
    }


def render(a):
    out = [f"{a['calls']} calls · {a['first']} to {a['last']} · {a['actors']} actor(s)",
           f"repeats within {a['window_min']} min: {a['repeats']} ({a['repeat_share']:.1%} of calls)"
           f" · waiting on jobs, counted apart: {a['waiting']}"]
    for r in a["top_repeats"]:
        out.append(f"  {r['times']}×  {r['actor']}  {r['call']}")
    out.append("most used: " + ", ".join(f"{t} {c}" for t, c in a["tools"]))
    out.append(f"notes searches: {a['searches']} · with a breadcrumb: {a['searches_labelled']}"
               f" · found nothing: {a['searches_empty']}")
    if a["searches"] and not a["searches_labelled"]:
        out.append("  (no breadcrumbs in this log yet: they are written from stage 2 on)")
    for q, c in a["empty_queries"]:
        out.append(f"  nothing for {q!r}" + (f" ({c}×)" if c > 1 else ""))
    if a["notes_found"]:
        out.append("notes found most: " + ", ".join(f"{n} {c}" for n, c in a["notes_found"]))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Repeated calls, found notes and empty searches in Loyd's audit log.")
    ap.add_argument("--file", default=None, help="audit log (default: LOYD_AUDIT_LOG)")
    ap.add_argument("--window", type=float, default=10, help="minutes within which the same call is a repeat")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    path = a.file or audit._path()
    if not path or not os.path.exists(path):
        print(f"audit_repeats: no audit log at {path!r} (LOYD_AUDIT_LOG)", file=sys.stderr)
        return 2
    res = analyse(read(path), a.window, a.top)
    print(json.dumps(res, indent=1) if a.json else render(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
