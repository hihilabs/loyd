#!/usr/bin/env python3
"""Notes-search eval: does search_kb bring back the right section? (crate labels, stage 0)

    python3 scripts/eval_kb.py                 # score kb/search_eval.jsonl against the notes on disk
    python3 scripts/eval_kb.py --misses        # also list what came back instead
    python3 scripts/eval_kb.py --shelf-given   # every case searched on its answer's shelf
    python3 scripts/eval_kb.py --json

Eval line (JSON): {"id", "q", "note", "heading", "accept"?: [[note, heading], ...], "shelf"?}.
A hit is a result whose note name is `note` and whose heading contains `heading` (no case);
`accept` lists other sections that are also a fair answer. `shelf`, when set, is passed to
the search. Scores:
  top1   the best result is a hit          top3   a hit is in the first three
  mrr    mean of 1/rank of the first hit in the first five (0 when none)
No model, no network, no tool is run: it only calls kb.search. The questions sit beside the notes they are about (not in evals/, which stays free of
deployment names), so a fork with its own notes brings its own questions. Stdlib only.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import kb  # noqa: E402

DEFAULT = os.path.join(ROOT, "kb", "search_eval.jsonl")
DEPTH = 5


class EvalError(Exception):
    pass


def load(path):
    cases, seen = [], set()
    with open(path) as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except ValueError as e:
                raise EvalError(f"{path}:{n}: not JSON ({e})")
            for key in ("id", "q", "note", "heading"):
                if not isinstance(c.get(key), str) or not c[key].strip():
                    raise EvalError(f"{path}:{n}: '{key}' is missing or empty")
            if c["id"] in seen:
                raise EvalError(f"{path}:{n}: id {c['id']!r} is used twice")
            seen.add(c["id"])
            for pair in c.get("accept", []):
                if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair)):
                    raise EvalError(f"{path}:{n}: each 'accept' entry is [note, heading]")
            cases.append(c)
    if not cases:
        raise EvalError(f"{path}: no cases")
    return cases


def check_targets(cases, sections):
    """Every expected (and accepted) section must exist, or a renamed heading would
    quietly turn into a miss. `sections` is [(note, heading)]."""
    for c in cases:
        for note, heading in [(c["note"], c["heading"])] + [tuple(p) for p in c.get("accept", [])]:
            if not any(n == note and heading.lower() in h.lower() for n, h in sections):
                raise EvalError(f"{c['id']}: no section matches {note} › {heading!r}")


def _is_hit(case, name, heading):
    wanted = [(case["note"], case["heading"])] + [tuple(p) for p in case.get("accept", [])]
    return any(name == n and h.lower() in heading.lower() for n, h in wanted)


def rank_of(case, hits):
    """1-based rank of the first hit in `hits` [(score, name, heading, body)], or 0."""
    for i, hit in enumerate(hits, 1):
        if _is_hit(case, hit[1], hit[2]):
            return i
    return 0


def run(cases, search=None):
    search = search or kb.search
    rows = []
    for c in cases:
        kwargs = {"shelf": c["shelf"]} if c.get("shelf") else {}
        hits = search(c["q"], DEPTH, **kwargs)
        rows.append({"id": c["id"], "q": c["q"], "rank": rank_of(c, hits),
                     "got": [f"{h[1]} › {h[2]}" for h in hits[:3]]})
    return rows


def summary(rows):
    n = len(rows)
    return {"cases": n,
            "top1": sum(1 for r in rows if r["rank"] == 1),
            "top3": sum(1 for r in rows if 1 <= r["rank"] <= 3),
            "mrr": round(sum(1 / r["rank"] for r in rows if r["rank"]) / n, 3)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Score Loyd's notes search on kb/search_eval.jsonl.")
    ap.add_argument("--file", default=DEFAULT)
    ap.add_argument("--misses", action="store_true", help="list cases whose best result is not a hit")
    ap.add_argument("--shelf-given", action="store_true",
                    help="search each case on the shelf its answer is on: the most a shelf filter can buy")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        cases = load(a.file)
        check_targets(cases, kb.section_names())
    except (EvalError, OSError) as e:
        print(f"eval_kb: {e}", file=sys.stderr)
        return 2
    if a.shelf_given:
        for c in cases:
            c["shelf"] = kb.shelf_of(c["note"])
    rows = run(cases)
    s = summary(rows)
    if a.json:
        print(json.dumps({"summary": s, "rows": rows}, indent=1))
        return 0
    print(f"notes search: top1 {s['top1']}/{s['cases']} · top3 {s['top3']}/{s['cases']} · mrr {s['mrr']}")
    if a.misses:
        for r in rows:
            if r["rank"] != 1:
                print(f"  {r['id']} rank {r['rank'] or '-'}: {r['q']}\n      got: {' | '.join(r['got']) or '(nothing)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
