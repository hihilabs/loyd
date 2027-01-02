#!/usr/bin/env python3
"""Tool-choice eval: does a model pick the right Loyd tool? (Pocket Loyd 1/n, kb/pocket-loyd.md)

    python3 scripts/eval_tools.py --model qwen2.5-coder:7b
    python3 scripts/eval_tools.py --model some-small:3b --url http://localhost:11434 --kits ops,netdiag
    python3 scripts/eval_tools.py --model m --no-core --json

For each task in evals/<set>.jsonl the model gets the task and the tool menu; the tool
call it makes is compared with the expected one. NO TOOL IS EVER RUN: this only reads
which call the model asks for (multi-step tasks hand back canned results), so it is safe
on any machine and needs no host access.

Eval line (JSON), three kinds (see load_evals):
  one call    {"id", "task", "tool", "args"?: {must-have args}, "accept"?: [fair alternatives]}
  no tool     {"id", "task", "tool": null}            answering without a call is right
  multi-step  {"id", "task", "steps": [{"tool", "args"?, "accept"?, "result"}, ...]}
plus optional "answer_has": words the final answer must contain. Scores per set:
  tool    made the expected call(s) (or accepted ones), or correctly made none
  args    ...and every must-have arg matches (text compared without case or extra spaces,
          numbers as text). An accepted alternative counts for `tool` only.
  answer  for cases with answer_has: finished with a text answer that contains them.
Per-kit sets (ops, netdiag) are easy on purpose; evals/hard.jsonl has the ambiguous,
no-tool and multi-step ones.

Two ways to play a case. The default is strict: one reply per step, and any call that is
not the expected one ends the case. --loop plays it through Loyd's real agent loop
(loyd_core.LoydAgent) with the canned results as its executor, so the repeat guard and
the step limit apply as they do in use: extra calls are counted, not fatal, and the
answer is whatever the loop ends with. Strict says how clean the model is; loop says
whether Loyd gets there.
The menu is the evaluated kits' tools plus Loyd's core tools (run_shell, read_file, ...),
because that is the menu Loyd really shows; --no-core measures the kits alone, and
--max-tools N cuts the menu to N (the expected tool is always kept) to see what a smaller
menu buys a small model. LOYD_PROFILE is honoured, so `LOYD_PROFILE=pocket ...` scores
the menu that profile really shows. LOYD_NUM_CTX and LOYD_LLM_THINK are honoured too.
Stdlib only.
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
from loyd_core import (LoydAgent, _extract_call, build_system,  # noqa: E402
                       missing_args_message, missing_required)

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


def set_kits(path):
    """The kits whose tools an eval set needs: its meta line's "kits", else the file's own name."""
    with open(path) as f:
        first = f.readline().strip()
    try:
        meta = json.loads(first).get("meta") if first else None
    except ValueError:
        meta = None
    if isinstance(meta, dict) and meta.get("kits"):
        return [str(k) for k in meta["kits"]]
    return [os.path.basename(path)[:-len(".jsonl")]]


def _check_call(where, by_name, tool, args, accept, strict_accept):
    """Validate one expected call; returns the accept list this menu can honour."""
    if tool not in by_name:
        raise EvalError(f"{where}: unknown tool {tool}")
    params = by_name[tool].get("parameters", {}).get("properties", {})
    for a in args or {}:
        if a not in params:
            raise EvalError(f"{where}: {tool} has no parameter '{a}'")
    missing = [t for t in accept or [] if t not in by_name]
    if missing and strict_accept:
        raise EvalError(f"{where}: unknown tool {missing[0]}")
    return [t for t in accept or [] if t in by_name]


def load_evals(path, schemas, strict_accept=True):
    """Read and validate one eval file against the tool menu. Returns the list of cases.

    Three kinds of case, all with "id" and "task":
      one call    "tool", optional must-have "args", optional "accept" (fair alternatives)
      no tool     "tool": null  -- the right move is to answer without calling anything
      multi-step  "steps": [{"tool", "args"?, "accept"?, "result": canned output}, ...]
                  the model must make these calls in order; each gets its canned result
                  back (nothing is run), and after the last one it should answer in text
    Any kind may add "answer_has": words the final answer must contain (a list inside the
    list = any one of those). The expected tool must exist. An `accept` alternative must
    too when strict_accept is on (the repo's own check); a run on a trimmed menu turns that
    off and just drops the alternatives that menu doesn't have. A first line of
    {"meta": {"kits": [...]}} names the kits a set needs and is not a case."""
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
            if n == 1 and "meta" in c:
                continue
            for key in ("id", "task"):
                if not isinstance(c.get(key), str) or not c[key].strip():
                    raise EvalError(f"{where}: '{key}' is required")
            if c["id"] in seen:
                raise EvalError(f"{where}: duplicate id {c['id']}")
            seen.add(c["id"])
            if "steps" in c:
                if not isinstance(c["steps"], list) or not c["steps"]:
                    raise EvalError(f"{where}: 'steps' must be a non-empty list")
                for i, st in enumerate(c["steps"], 1):
                    if not isinstance(st, dict) or not isinstance(st.get("result"), str):
                        raise EvalError(f"{where}: step {i} needs a 'tool' and a canned 'result'")
                    st["accept"] = _check_call(f"{where} step {i}", by_name, st.get("tool"), st.get("args"),
                                               st.get("accept"), strict_accept)
            elif "tool" not in c:
                raise EvalError(f"{where}: 'tool' is required")
            elif c["tool"] is not None:
                if not isinstance(c["tool"], str) or not c["tool"].strip():
                    raise EvalError(f"{where}: 'tool' is required")
                c["accept"] = _check_call(where, by_name, c["tool"], c.get("args"), c.get("accept"), strict_accept)
            if c.get("answer_has") and "steps" not in c and c.get("tool") is not None:
                raise EvalError(f"{where}: 'answer_has' needs a no-tool or multi-step case "
                                "(a one-call case never sees the tool's output)")
            has = c.get("answer_has", [])
            if not isinstance(has, list) or not all(isinstance(h, str) or (isinstance(h, list) and h) for h in has):
                raise EvalError(f"{where}: 'answer_has' must be a list of words (or lists of alternatives)")
            cases.append(c)
    return cases


def _norm(v):
    return " ".join(str(v).split()).lower()


def score(case, name, args):
    """(tool_ok, args_ok) for one call the model made against one expected call (a
    single-call case or one step). name may be None; an expected tool of None means
    "no call is the right answer"."""
    if case.get("tool") is None:
        return name is None, name is None
    if name == case["tool"]:
        want = case.get("args") or {}
        return True, all(k in (args or {}) and _norm(args[k]) == _norm(v) for k, v in want.items())
    return name in (case.get("accept") or []), False


def answer_ok(case, text):
    """None when the case sets no answer_has; else whether the answer holds every word
    (for a list entry: any one of its alternatives), ignoring case."""
    has = case.get("answer_has")
    if not has:
        return None
    low = (text or "").lower()
    return all(any(alt.lower() in low for alt in (h if isinstance(h, list) else [h])) for h in has)


def _expected_tools(case):
    if "steps" in case:
        return [st["tool"] for st in case["steps"]]
    return [case["tool"]] if case.get("tool") else []


def menu_for(case, schemas, max_tools):
    """The tool menu shown for one case; with max_tools, a stable cut that keeps the expected tool(s)."""
    if not max_tools or len(schemas) <= max_tools:
        return schemas
    want = _expected_tools(case)
    keep = [s for s in schemas if s["function"]["name"] in want]
    rest = [s for s in schemas if s["function"]["name"] not in want]
    return (keep + rest)[:max_tools]


def chat(url, model, messages, schemas, timeout=120, num_ctx=None):
    """One turn. Context and thinking follow Loyd's own settings (LOYD_NUM_CTX, LOYD_LLM_THINK)."""
    if (os.getenv("LOYD_LLM_API", "") or "ollama").strip().lower() == "openai":
        # An OpenAI-style server (llama.cpp, Basalt, vLLM): use Loyd's own client, which
        # turns the messages into that shape and back. It sends no temperature, as in use.
        return LoydAgent(model=model, ollama_url=url, timeout=timeout)._chat(messages, tools=schemas)[0]
    num_ctx = int(num_ctx or os.getenv("LOYD_NUM_CTX", "").strip() or 8192)
    payload = {"model": model, "stream": False, "tools": schemas,
               "options": {"num_ctx": num_ctx, "temperature": 0}, "messages": messages}
    think = os.getenv("LOYD_LLM_THINK", "").strip().lower()
    if think not in ("", "default"):
        payload["think"] = think not in ("off", "0", "false", "no")
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read()).get("message", {})


def ask(url, model, system, task, schemas, timeout=120, num_ctx=None):
    return chat(url, model, [{"role": "system", "content": system}, {"role": "user", "content": task}],
                schemas, timeout, num_ctx)


def run_case(case, url, model, system, menu, timeout=120):
    """Play one case against the model. Returns its report row. Nothing is executed:
    a multi-step case feeds each expected call its canned result."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": case["task"]}]
    steps = case["steps"] if "steps" in case else [case]
    row = {"id": case["id"], "task": case["task"], "kind": "steps" if "steps" in case else
           ("no-tool" if case.get("tool") is None else "call"),
           "expected": " -> ".join(_expected_tools(case)) or "(no tool)",
           "got": None, "got_args": None, "tool_ok": True, "args_ok": True, "alt": False, "steps_done": 0}
    msg = {}
    try:
        for st in steps:
            msg = chat(url, model, messages, menu, timeout)
            name, args, source = _extract_call(msg)
            row["got"], row["got_args"] = name, args
            t_ok, a_ok = score(st, name, args)
            row["tool_ok"] &= t_ok
            row["args_ok"] &= a_ok
            row["alt"] |= t_ok and st.get("tool") is not None and name != st["tool"]
            if not t_ok or "steps" not in case:
                break
            row["steps_done"] += 1
            messages.append({"role": "assistant", "content": msg.get("content", "") or "",
                             **({"tool_calls": msg["tool_calls"]} if source == "native" else {})})
            messages.append({"role": "tool", "name": name, "content": st["result"]} if source == "native" else
                            {"role": "user", "content": f"Observation from {name}:\n{st['result']}\n\n"
                                                        "Answer now if you can, or call a DIFFERENT tool."})
        else:                                            # every step matched: the next reply should be the answer
            msg = chat(url, model, messages, menu, timeout)
            extra = _extract_call(msg)[0]
            if extra is not None:
                row["extra_call"] = extra
        if case.get("answer_has"):
            finished = row["tool_ok"] and "extra_call" not in row and (
                "steps" in case or _extract_call(msg)[0] is None)
            row["answer_ok"] = bool(finished and answer_ok(case, msg.get("content")))
    except Exception as e:                               # noqa: BLE001 — one dead call is a miss, not a crash
        row.update(tool_ok=False, args_ok=False, error=f"{type(e).__name__}: {e}")
        if case.get("answer_has"):
            row["answer_ok"] = False
    row["args_ok"] &= row["tool_ok"]
    return row


WITHHELD = "(eval: this tool is not available in this exercise)"


class _CaseOver(Exception):
    """A one-call case ends at its first call: there is no canned output to go on with."""


def run_case_loop(case, url, model, system, menu, timeout=120, max_iters=8):
    """Play one case through Loyd's REAL agent loop (loyd_core.LoydAgent), with canned
    results as the executor. Unlike run_case, an extra call does not end the case: the
    loop's own guards (repeat guard, step limit) decide how it ends, as in real use.

      tool_ok    every expected call was made, in order (other calls may come between);
                 for a no-tool case: no call at all
      args_ok    ...each with its must-have args
      answer_ok  the loop ended with a final answer that holds the expected facts
      extra_calls  in a multi-step case, calls that were not the next expected one (each got
                 a "not available" reply). A one-call case stops at its first call.
      bad_calls  calls that left a required argument out: they get Loyd's own "called
                 without ..." reply (tools.execute_tool's guard) and are not run
      outcome    how the loop ended: final | empty | step_limit | error"""
    steps = case["steps"] if "steps" in case else ([case] if case.get("tool") else [])
    row = {"id": case["id"], "task": case["task"], "kind": "steps" if "steps" in case else
           ("no-tool" if case.get("tool") is None else "call"),
           "expected": " -> ".join(_expected_tools(case)) or "(no tool)",
           "got": None, "got_args": None, "tool_ok": True, "args_ok": True, "alt": False,
           "steps_done": 0, "extra_calls": 0, "bad_calls": 0, "calls": []}

    by_name = {s["function"]["name"]: s["function"] for s in menu}

    def execute(name, args):
        row["calls"].append(name)
        i = row["steps_done"]
        gaps = missing_required(by_name.get(name), args)
        if gaps and row["kind"] == "steps":              # what Loyd itself replies: nothing ran, say what is needed
            row["bad_calls"] += 1
            return missing_args_message(by_name[name], gaps)
        if row["kind"] == "call":                        # scored on the first call alone, as in strict mode
            t_ok, a_ok = score(case, name, args)
            row["steps_done"] = 1 if t_ok else 0
            row["args_ok"] &= a_ok
            row["alt"] |= t_ok and name != case["tool"]
            row["got"], row["got_args"] = name, args
            raise _CaseOver()
        if i < len(steps):
            t_ok, a_ok = score(steps[i], name, args)
            if t_ok:
                row["steps_done"] += 1
                row["args_ok"] &= a_ok
                row["alt"] |= name != steps[i]["tool"]
                if not a_ok:
                    row["got"], row["got_args"] = name, args
                return steps[i].get("result", WITHHELD)
        row["extra_calls"] += 1
        if row["got"] is None:                           # remember the first call that went astray
            row["got"], row["got_args"] = name, args
        return WITHHELD

    agent = LoydAgent(model=model, ollama_url=url, tool_schemas=menu, execute=execute, system=system,
                      max_iters=max_iters, timeout=timeout)
    try:
        answer = agent.run(case["task"])
    except _CaseOver:
        answer = ""
    except Exception as e:                               # noqa: BLE001 — one dead case is a miss, not a crash
        answer, row["error"] = "", f"{type(e).__name__}: {e}"
    row["outcome"] = agent.last_outcome
    if agent.last_outcome == "error":
        row.setdefault("error", answer)
    row["tool_ok"] = ("error" not in row and row["steps_done"] == len(steps)
                      and (bool(steps) or not row["calls"]))
    row["args_ok"] &= row["tool_ok"]
    if row["kind"] == "steps" and not row["tool_ok"] and row["got"] is None and "error" not in row:
        row["stopped_early"] = steps[row["steps_done"]]["tool"]       # it answered instead of making this call
    if case.get("answer_has"):
        row["answer_ok"] = bool(row["tool_ok"] and agent.last_outcome == "final" and answer_ok(case, answer))
    return row


def run(model, url, set_names, core=True, max_tools=0, eval_dir=EVAL_DIR, kits_directory=None, timeout=120,
        loop=False):
    """Run every case of the named eval sets. Returns {"model", "kits": {set: {...}}, "total": {...}}
    ("kits" because most sets are one kit's; a set's meta line can name several kits)."""
    paths = {name: os.path.join(eval_dir, f"{name}.jsonl") for name in set_names}
    kit_names = []
    for name in set_names:
        if not os.path.isfile(paths[name]):
            raise EvalError(f"no eval set {name} ({paths[name]})")
        kit_names += [k for k in set_kits(paths[name]) if k not in kit_names]
    kit_tools, core_tools = kit_schemas(kit_names, kits_directory), core_schemas()
    schemas = kit_tools + (core_tools if core else [])
    known = kit_tools + core_tools        # eval lines are checked against every tool, whatever the menu
    system = build_system()
    import tools
    gone = set(tools.MISSING_TOOLS)       # LOYD_HIDE_MISSING: score the menu this box really shows
    schemas = [s for s in schemas if s["function"]["name"] not in gone]
    known += [s for s in tools.ALL_SCHEMAS if s["function"]["name"] in gone - {k["function"]["name"] for k in known}]
    report = {"model": model, "tools_in_menu": len(schemas), "max_tools": max_tools, "kits": {}, "skipped": 0,
              "mode": "loop" if loop else "strict"}
    play = run_case_loop if loop else run_case
    for name in set_names:
        every = load_evals(paths[name], known, strict_accept=False)
        cases = [c for c in every if not gone & set(_expected_tools(c))]
        report["skipped"] += len(every) - len(cases)
        report["kits"][name] = _tally([play(c, url, model, system, menu_for(c, schemas, max_tools), timeout)
                                       for c in cases])
    report["total"] = _tally([r for k in report["kits"].values() for r in k["cases"]])
    del report["total"]["cases"]
    return report


def _tally(rows):
    n = len(rows)
    answered = [r for r in rows if "answer_ok" in r]
    return {"cases": rows, "n": n,
            "tool_ok": sum(r["tool_ok"] for r in rows),
            "args_ok": sum(r["args_ok"] and not r["alt"] for r in rows),
            "tool_acc": round(sum(r["tool_ok"] for r in rows) / n, 3) if n else 0.0,
            "args_acc": round(sum(r["args_ok"] and not r["alt"] for r in rows) / n, 3) if n else 0.0,
            "answer_n": len(answered), "answer_ok": sum(r["answer_ok"] for r in answered),
            "extra_calls": sum(r.get("extra_calls", 0) for r in rows),
            "bad_calls": sum(r.get("bad_calls", 0) for r in rows),
            "errors": sum(1 for r in rows if r.get("error"))}


def _line(label, k):
    out = (f"{label:<10} tool {k['tool_ok']}/{k['n']} ({k['tool_acc']:.0%})   "
           f"tool+args {k['args_ok']}/{k['n']} ({k['args_acc']:.0%})")
    if k["answer_n"]:
        out += f"   answer {k['answer_ok']}/{k['answer_n']}"
    if k.get("extra_calls"):
        out += f"   {k['extra_calls']} extra call(s)"
    if k.get("bad_calls"):
        out += f"   {k['bad_calls']} call(s) missing arguments"
    return out


def render(report):
    out = [f"model {report['model']} · {report['tools_in_menu']} tools in the menu"
           + (f" (cut to {report['max_tools']})" if report["max_tools"] else "")
           + (f" · {report['skipped']} cases skipped: their tool can't run here" if report.get("skipped") else "")
           + (" · through Loyd's real loop" if report.get("mode") == "loop" else "")]
    for name, k in report["kits"].items():
        out.append(_line(name, k))
        for r in k["cases"]:
            got = r.get("error") or (f"{r['got']}({json.dumps(r['got_args'] or {})})" if r["got"] else "no tool call")
            at = f" at step {r['steps_done'] + 1}" if r["kind"] == "steps" else ""
            if r.get("stopped_early"):
                out.append(f"  ✗ {r['id']} stopped after step {r['steps_done']}: answered without calling "
                           f"{r['stopped_early']} (wanted {r['expected']})")
            elif not r["tool_ok"]:
                out.append(f"  ✗ {r['id']} wrong tool{at}: wanted {r['expected']}, got {got}")
            elif r["alt"]:                               # a fair alternative: counts for tool, not tool+args
                out.append(f"  ~ {r['id']} accepted alternative: {r['got']} (wanted {r['expected']})")
            elif not r["args_ok"]:
                out.append(f"  ✗ {r['id']} wrong args{at}: wanted {r['expected']}, got {got}")
            if r["tool_ok"] and r.get("answer_ok") is False:
                why = (f"called {r['extra_call']} instead of answering" if r.get("extra_call")
                       else f"ended as {r['outcome']} without a usable answer"
                       if r.get("outcome") not in (None, "final") else "answer missed the point")
                out.append(f"  ✗ {r['id']} {why}")
    t = report["total"]
    out.append(_line("total", t) + (f"   {t['errors']} call(s) failed" if t["errors"] else ""))
    return "\n".join(out)


def available_kits(eval_dir=EVAL_DIR):
    return sorted(f[:-6] for f in os.listdir(eval_dir) if f.endswith(".jsonl"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Score a model on picking the right Loyd tool. Runs no tools.")
    ap.add_argument("--model", required=True, help="ollama model name")
    ap.add_argument("--url", default=os.getenv("OLLAMA_URL", "http://localhost:11434"))
    ap.add_argument("--kits", "--sets", dest="kits", default="",
                    help="comma-separated eval sets (evals/<name>.jsonl); default: all of them")
    ap.add_argument("--no-core", action="store_true", help="menu = the kits' tools only")
    ap.add_argument("--max-tools", type=int, default=0, help="cut the menu to N tools (expected tool kept)")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--api", choices=["ollama", "openai"],
                    help="how the model server speaks (default: LOYD_LLM_API, else ollama); "
                         "openai = /v1/chat/completions, e.g. llama.cpp or Basalt")
    ap.add_argument("--loop", action="store_true",
                    help="play each case through Loyd's real agent loop (repeat guard, step limit) "
                         "instead of failing on the first extra call")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    ap.add_argument("--num-ctx", type=int, default=0, help="context window (default: LOYD_NUM_CTX, else 8192)")
    ap.add_argument("--think", choices=["on", "off", "default"], help="ask the model to think (default: LOYD_LLM_THINK)")
    a = ap.parse_args(argv)
    if a.num_ctx:
        os.environ["LOYD_NUM_CTX"] = str(a.num_ctx)
    if a.think:
        os.environ["LOYD_LLM_THINK"] = a.think
    if a.api:
        os.environ["LOYD_LLM_API"] = a.api
    names = [k.strip() for k in a.kits.split(",") if k.strip()] or available_kits()
    try:
        report = run(a.model, a.url, names, core=not a.no_core, max_tools=a.max_tools, timeout=a.timeout,
                     loop=a.loop)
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
