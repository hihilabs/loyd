#!/usr/bin/env python3
"""Tool-choice eval: does a model pick the right Loyd tool? (Pocket Loyd 1/n, kb/pocket-loyd.md)

    python3 scripts/eval_tools.py --model qwen2.5-coder:7b
    python3 scripts/eval_tools.py --model some-small:3b --url http://localhost:11434 --kits ops,netdiag
    python3 scripts/eval_tools.py --model m --no-core --json

For each task in evals/<kit>.jsonl the model gets the task and the tool menu, once; its
first tool call is compared with the expected one. NO TOOL IS EVER RUN: this only reads
which call the model asks for, so it is safe on any machine and needs no host access.

Eval line (JSON):  {"id", "task", "tool", "args"?: {must-have args}, "accept"?: [other tools
that would also be a fair answer]}.  Scores per kit:
  tool   picked the expected tool (or an accepted one)
  args   ...and, for the expected tool, every must-have arg matches (text compared without
         case or extra spaces, numbers as text). An accepted alternative counts for `tool` only.
The menu is the evaluated kits' tools plus Loyd's core tools (run_shell, read_file, ...),
because that is the menu Loyd really shows; --no-core measures the kits alone, and
--max-tools N cuts the menu to N (the expected tool is always kept) to see what a smaller
menu buys a small model. LOYD_PROFILE is honoured, so `LOYD_PROFILE=pocket ...` scores
the menu that profile really shows. Stdlib only.
"""
import argparse
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import profiles  # noqa: E402
profiles.apply()   # LOYD_PROFILE=pocket scores the menu that profile really shows

import kits  # noqa: E402
from loyd_core import _extract_call, build_system  # noqa: E402

EVAL_DIR = os.path.join(ROOT, "evals")


class EvalError(Exception):
    pass


def kit_schemas(names, directory=None):
    """Tool schemas for the named kits (verified commands only), without registering anything."""
    schemas = []
    kits.install(schemas, {}, set(), lambda line, timeout: "", names=names, directory=directory)
    return schemas


def core_schemas():
    """Loyd's own tools, minus any kit tools the environment happens to have installed."""
    import tools
    return [s for s in tools.TOOL_SCHEMAS if s["function"]["name"] not in tools.KITS]


def load_evals(path, schemas, strict_accept=True):
    """Read and validate one eval file against the tool menu. Returns the list of cases.
    The expected tool must exist. An `accept` alternative must too when strict_accept is
    on (the repo's own check); a run on a trimmed menu turns that off and just drops the
    alternatives that menu doesn't have, since the model can't pick them anyway."""
    by_name = {s["function"]["name"]: s["function"] for s in schemas}
    cases, seen = [], set()
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            where = f"{os.path.basename(path)}:{n}"
            try:
                c = json.loads(line)
            except ValueError as e:
                raise EvalError(f"{where}: not JSON ({e})")
            for key in ("id", "task", "tool"):
                if not isinstance(c.get(key), str) or not c[key].strip():
                    raise EvalError(f"{where}: '{key}' is required")
            if c["id"] in seen:
                raise EvalError(f"{where}: duplicate id {c['id']}")
            seen.add(c["id"])
            if c["tool"] not in by_name:
                raise EvalError(f"{where}: unknown tool {c['tool']}")
            missing = [t for t in c.get("accept", []) if t not in by_name]
            if missing and strict_accept:
                raise EvalError(f"{where}: unknown tool {missing[0]}")
            if missing:
                c["accept"] = [t for t in c["accept"] if t in by_name]
            params = by_name[c["tool"]].get("parameters", {}).get("properties", {})
            for a in c.get("args", {}):
                if a not in params:
                    raise EvalError(f"{where}: {c['tool']} has no parameter '{a}'")
            cases.append(c)
    return cases


def _norm(v):
    return " ".join(str(v).split()).lower()


def score(case, name, args):
    """(tool_ok, args_ok) for the call the model made (name may be None)."""
    if name == case["tool"]:
        want = case.get("args", {})
        return True, all(k in (args or {}) and _norm(args[k]) == _norm(v) for k, v in want.items())
    return name in case.get("accept", []), False


def menu_for(case, schemas, max_tools):
    """The tool menu shown for one case; with max_tools, a stable cut that keeps the expected tool."""
    if not max_tools or len(schemas) <= max_tools:
        return schemas
    keep = [s for s in schemas if s["function"]["name"] == case["tool"]]
    rest = [s for s in schemas if s["function"]["name"] != case["tool"]]
    return (keep + rest)[:max_tools]


def ask(url, model, system, task, schemas, timeout=120, num_ctx=8192):
    body = json.dumps({"model": model, "stream": False, "tools": schemas,
                       "options": {"num_ctx": num_ctx, "temperature": 0},
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": task}]}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read()).get("message", {})


def run(model, url, kit_names, core=True, max_tools=0, eval_dir=EVAL_DIR, kits_directory=None, timeout=120):
    """Run every case for the kits. Returns {"model", "kits": {kit: {...}}, "total": {...}}."""
    kit_tools, core_tools = kit_schemas(kit_names, kits_directory), core_schemas()
    schemas = kit_tools + (core_tools if core else [])
    known = kit_tools + core_tools        # eval lines are checked against every tool, whatever the menu
    system = build_system()
    report = {"model": model, "tools_in_menu": len(schemas), "max_tools": max_tools, "kits": {}}
    for kit in kit_names:
        cases = load_evals(os.path.join(eval_dir, f"{kit}.jsonl"), known, strict_accept=False)
        rows = []
        for c in cases:
            try:
                name, args, _ = _extract_call(ask(url, model, system, c["task"], menu_for(c, schemas, max_tools),
                                                  timeout=timeout))
                err = ""
            except Exception as e:                       # noqa: BLE001 — one dead call is a miss, not a crash
                name, args, err = None, None, f"{type(e).__name__}: {e}"
            tool_ok, args_ok = score(c, name, args)
            rows.append({"id": c["id"], "task": c["task"], "expected": c["tool"], "got": name, "got_args": args,
                         "tool_ok": tool_ok, "args_ok": args_ok, **({"error": err} if err else {})})
        report["kits"][kit] = _tally(rows)
    report["total"] = _tally([r for k in report["kits"].values() for r in k["cases"]])
    del report["total"]["cases"]
    return report


def _tally(rows):
    n = len(rows)
    with_args = [r for r in rows if r["got"] == r["expected"]]
    return {"cases": rows, "n": n,
            "tool_ok": sum(r["tool_ok"] for r in rows),
            "args_ok": sum(r["args_ok"] for r in with_args),
            "tool_acc": round(sum(r["tool_ok"] for r in rows) / n, 3) if n else 0.0,
            "args_acc": round(sum(r["args_ok"] for r in with_args) / n, 3) if n else 0.0,
            "errors": sum(1 for r in rows if r.get("error"))}


def render(report):
    out = [f"model {report['model']} · {report['tools_in_menu']} tools in the menu"
           + (f" (cut to {report['max_tools']})" if report["max_tools"] else "")]
    for kit, k in report["kits"].items():
        out.append(f"{kit:<10} tool {k['tool_ok']}/{k['n']} ({k['tool_acc']:.0%})   "
                   f"tool+args {k['args_ok']}/{k['n']} ({k['args_acc']:.0%})")
        for r in k["cases"]:
            if not (r["tool_ok"] and (r["args_ok"] or r["got"] != r["expected"])):
                got = r.get("error") or (f"{r['got']}({json.dumps(r['got_args'] or {})})" if r["got"] else "no tool call")
                why = "wrong args" if r["tool_ok"] else "wrong tool"
                out.append(f"  ✗ {r['id']} {why}: wanted {r['expected']}, got {got}")
            elif r["got"] != r["expected"]:              # a fair alternative: counts for tool, not tool+args
                out.append(f"  ~ {r['id']} accepted alternative: {r['got']} (wanted {r['expected']})")
    t = report["total"]
    out.append(f"{'total':<10} tool {t['tool_ok']}/{t['n']} ({t['tool_acc']:.0%})   "
               f"tool+args {t['args_ok']}/{t['n']} ({t['args_acc']:.0%})"
               + (f"   {t['errors']} call(s) failed" if t["errors"] else ""))
    return "\n".join(out)


def available_kits(eval_dir=EVAL_DIR):
    return sorted(f[:-6] for f in os.listdir(eval_dir) if f.endswith(".jsonl"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Score a model on picking the right Loyd tool. Runs no tools.")
    ap.add_argument("--model", required=True, help="ollama model name")
    ap.add_argument("--url", default=os.getenv("OLLAMA_URL", "http://localhost:11434"))
    ap.add_argument("--kits", default="", help="comma-separated; default: every kit with an evals/<kit>.jsonl")
    ap.add_argument("--no-core", action="store_true", help="menu = the kits' tools only")
    ap.add_argument("--max-tools", type=int, default=0, help="cut the menu to N tools (expected tool kept)")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    a = ap.parse_args(argv)
    names = [k.strip() for k in a.kits.split(",") if k.strip()] or available_kits()
    try:
        report = run(a.model, a.url, names, core=not a.no_core, max_tools=a.max_tools, timeout=a.timeout)
    except (EvalError, kits.KitError, OSError) as e:
        print(f"eval_tools: {e}", file=sys.stderr)
        return 2
    t = report["total"]
    if t["n"] and t["errors"] == t["n"]:                 # nothing answered: not a score, a dead model server
        first = next(r["error"] for k in report["kits"].values() for r in k["cases"] if r.get("error"))
        print(f"eval_tools: no answer from {a.model} at {a.url} for any task ({first})", file=sys.stderr)
        return 3
    print(json.dumps(report, indent=2) if a.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
