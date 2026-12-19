"""Breadcrumbs on tool calls (crate labels, stage 2): the audit line says what a notes
search found, and scripts/audit_repeats.py reads repeats and empty searches off the log."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import audit  # noqa: E402
import audit_repeats as ar  # noqa: E402
import kb  # noqa: E402
import tools  # noqa: E402


def _log(monkeypatch, tmp_path):
    p = tmp_path / "audit.jsonl"
    monkeypatch.setenv("LOYD_AUDIT_LOG", str(p))
    return p


def _lines(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def test_search_leaves_a_breadcrumb_of_where_it_found_the_answer(monkeypatch, tmp_path):
    p = _log(monkeypatch, tmp_path)
    tools.execute_tool("search_kb", {"query": "DNS failing 1.1.1.1 answers", "limit": 5}, actor="t")
    tools.execute_tool("search_kb", {"query": "zzqqxxnonexistent"}, actor="t")
    tools.execute_tool("read_kb", {"name": "kb/tokyo7.md"}, actor="t")
    a, b, c = _lines(p)
    assert a["crumb"].startswith("kb/runbooks/outage.md › Runbook: something is out › STOP at 3: DNS failing | ")
    assert a["crumb"].count(" | ") == 2 and "score" not in a["crumb"]            # three paths, no more
    assert b["crumb"] == kb.NO_MATCH
    assert "crumb" not in c                                                       # only tools that can label


def test_a_breadcrumb_never_quotes_the_note(monkeypatch, tmp_path):
    p = _log(monkeypatch, tmp_path)
    out = tools.execute_tool("search_kb", {"query": "gpu1 vision worker port 11435"}, actor="t")
    crumb = _lines(p)[0]["crumb"]
    assert "11435" in out and "11435" not in crumb and len(crumb) <= 300


def test_a_failing_label_does_not_break_the_call(monkeypatch, tmp_path):
    p = _log(monkeypatch, tmp_path)
    monkeypatch.setitem(tools._CRUMBS, "search_kb", lambda args, result: 1 / 0)
    assert tools.execute_tool("search_kb", {"query": "dns"}, actor="t").startswith("## ")
    assert "crumb" not in _lines(p)[0]


def test_audit_tail_shows_the_breadcrumb(monkeypatch, tmp_path):
    _log(monkeypatch, tmp_path)
    audit.record("t", "search_kb", {"query": "x"}, "ok", crumb="kb/a.md › A\n  | kb/b.md › B")
    audit.record("t", "run_shell", {"command": "df"}, "ok")
    first, second = tools.audit_tail(5).splitlines()
    assert first.endswith("-> ok  ~ kb/a.md › A | kb/b.md › B") and second.endswith("-> ok")


def _rec(ts, tool, args, actor="mcp:a", crumb=None):
    r = {"ts": f"2026-12-18T{ts}+0000", "actor": actor, "tool": tool, "args": args, "outcome": "ok"}
    if crumb:
        r["crumb"] = crumb
    return r


def test_repeats_waiting_and_empty_searches():
    recs = [
        _rec("10:00:00", "list_projects", {}),
        _rec("10:01:00", "list_projects", {}, actor="mcp:b"),                # another actor: not a repeat
        _rec("10:04:00", "list_projects", {}),                               # repeat
        _rec("10:05:00", "ops_disk_usage", {"path": "/mnt/user "}),
        _rec("10:06:00", "ops_disk_usage", {"path": "/mnt/user"}),           # repeat (spaces ignored)
        _rec("10:30:00", "ops_disk_usage", {"path": "/mnt/user"}),           # outside the window
        _rec("10:31:00", "job_output", {"name": "j"}),
        _rec("10:31:30", "job_output", {"name": "j"}),                       # waiting, counted apart
        _rec("10:32:00", "run_shell", {"command": "sleep 25"}),
        _rec("10:32:30", "run_shell", {"command": "sleep 25"}),              # waiting
        _rec("10:40:00", "search_kb", {"query": "plex backup"}, crumb="kb/tokyo7.md › Tokyo7 › Plex | MCP.md › x"),
        _rec("10:41:00", "search_kb", {"query": "basalt inference"}, crumb="no match"),
        _rec("10:42:00", "search_kb", {"query": "old line"}),                # before stage 2: no crumb
    ]
    a = ar.analyse(recs)
    assert (a["calls"], a["repeats"], a["waiting"], a["actors"]) == (13, 2, 2, 2)
    assert a["repeat_share"] == round(2 / 13, 3)
    assert {r["call"] for r in a["top_repeats"]} == {"list_projects()", "ops_disk_usage(path='/mnt/user')"}
    assert (a["searches"], a["searches_labelled"], a["searches_empty"]) == (3, 2, 1)
    assert a["empty_queries"] == [("basalt inference", 1)] and a["notes_found"] == [("kb/tokyo7.md", 1)]
    text = ar.render(a)
    assert "repeats within 10 min: 2 (15.4% of calls)" in text and "nothing for 'basalt inference'" in text
    assert ar.analyse(recs, window_min=0.5)["repeats"] == 0


def test_main_reads_the_log_and_skips_bad_lines(monkeypatch, tmp_path, capsys):
    p = _log(monkeypatch, tmp_path)
    assert ar.main([]) == 2                                                  # no log yet
    capsys.readouterr()
    tools.execute_tool("search_kb", {"query": "dns failing"}, actor="t")
    tools.execute_tool("search_kb", {"query": "dns failing"}, actor="t")
    with open(p, "a") as f:
        f.write("not json\n{}\n")
    assert ar.main([]) == 0
    out = capsys.readouterr().out
    assert out.startswith("2 calls") and "repeats within 10 min: 1" in out and "kb/runbooks/outage.md 2" in out
    assert ar.main(["--json", "--file", str(p)]) == 0
    assert json.loads(capsys.readouterr().out)["searches_labelled"] == 2
    assert ar.analyse([])["calls"] == 0
