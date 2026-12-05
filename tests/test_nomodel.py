"""No-model mode: tools and notes driven by hand, through the same gates as a model's call."""
import pytest

import cli
import nomodel

MENU = [
    {"type": "function", "function": {"name": "ops_memory", "description": "[ops kit] RAM and swap. More.",
                                      "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {"name": "netdiag_ping", "description": "[netdiag kit] Ping a host.",
                                      "parameters": {"type": "object", "required": ["host"], "properties": {
                                          "count": {"type": "integer", "minimum": 1, "maximum": 10, "description": "pings"},
                                          "host": {"type": "string", "description": "hostname or IP"}}}}},
    {"type": "function", "function": {"name": "netdiag_dns_lookup", "description": "Look up a record.",
                                      "parameters": {"type": "object", "required": ["name"], "properties": {
                                          "name": {"type": "string"},
                                          "type": {"type": "string", "enum": ["A", "MX"]}}}}},
    {"type": "function", "function": {"name": "write_file", "description": "Write a file.",
                                      "parameters": {"type": "object", "required": ["path", "content"], "properties": {
                                          "path": {"type": "string"}, "content": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "search_kb", "description": "Search the notes.",
                                      "parameters": {"type": "object", "required": ["query"], "properties": {
                                          "query": {"type": "string"}}}}},
]


def answers(*replies):
    it, asked = iter(replies), []

    def ask(prompt):
        asked.append(prompt)
        return next(it)
    ask.asked = asked
    return ask


def no_ask(prompt):
    pytest.fail(f"asked: {prompt}")


def recorder():
    calls = []
    return calls, lambda name, args: calls.append((name, args)) or f"ran {name}"


def test_menu_text_numbers_tools_and_marks_writes():
    text = nomodel.menu_text(MENU, {"write_file"})
    lines = text.splitlines()
    assert lines[0] == "  1  ops_memory — [ops kit] RAM and swap"
    assert "  4  write_file (asks y/N) — Write a file" in lines


@pytest.mark.parametrize("key,want", [
    ("1", "ops_memory"), ("5", "search_kb"), ("netdiag_ping", "netdiag_ping"),
    ("memory", "ops_memory"), ("PING", "netdiag_ping"),
])
def test_find_tool(key, want):
    schema, why = nomodel.find_tool(MENU, key)
    assert schema["function"]["name"] == want and why is None


@pytest.mark.parametrize("key,why", [
    ("0", "no tool number 0"), ("9", "no tool number 9"), ("zzz", "no tool matches 'zzz'"),
    ("netdiag", "matches 2 tools: netdiag_ping, netdiag_dns_lookup"), ("", "no tool named"),
])
def test_find_tool_misses(key, why):
    schema, got = nomodel.find_tool(MENU, key)
    assert schema is None and why in got


def test_collect_args_asks_required_first_and_skips_empty_optionals():
    ask = answers("example.com", "")
    assert nomodel.collect_args(MENU[1], ask) == {"host": "example.com"}
    assert "host" in ask.asked[0] and "optional" in ask.asked[1] and "count" in ask.asked[1]


def test_collect_args_converts_and_reasks_bad_values(capsys):
    assert nomodel.collect_args(MENU[1], answers("h", "lots", "99", "3")) == {"host": "h", "count": 3}
    out = capsys.readouterr().out
    assert "needs a whole number" in out and "between 1 and 10" in out
    assert nomodel.collect_args(MENU[2], answers("example.com", "TXT", "MX")) == {"name": "example.com", "type": "MX"}
    with pytest.raises(nomodel.Cancelled, match="count: needs a whole number"):
        nomodel.collect_args(MENU[1], answers("h", "a", "b", "c"))


def test_collect_args_given_values_skip_the_questions_and_are_checked():
    assert nomodel.collect_args(MENU[1], no_ask, {"host": "h", "count": "2"}) == {"host": "h", "count": 2}
    assert nomodel.collect_args(MENU[1], no_ask, {"host": "h"}) == {"host": "h"}          # optional rest: not asked
    assert nomodel.collect_args(MENU[2], answers("example.com"), {"type": "MX"}) == \
        {"name": "example.com", "type": "MX"}                                              # missing required: asked
    with pytest.raises(nomodel.Cancelled, match="count: must be between 1 and 10"):
        nomodel.collect_args(MENU[1], no_ask, {"host": "h", "count": "50"})
    with pytest.raises(nomodel.Cancelled, match="no parameter: hots"):
        nomodel.collect_args(MENU[1], no_ask, {"hots": "h"})
    with pytest.raises(nomodel.Cancelled, match="host is required"):
        nomodel.collect_args(MENU[1], answers(""))


def test_run_tool_runs_through_the_executor():
    calls, execute = recorder()
    assert nomodel.run_tool(MENU, "ping", answers("example.com", "2"), execute) == "ran netdiag_ping"
    assert calls == [("netdiag_ping", {"host": "example.com", "count": 2})]
    assert "no tool matches 'nope'" in nomodel.run_tool(MENU, "nope", no_ask, execute)
    assert nomodel.run_tool(MENU, "ping", answers(""), execute) == "cancelled: host is required"
    assert len(calls) == 1


def test_run_tool_write_needs_a_yes():
    calls, execute = recorder()
    gate = lambda name, args: name == "write_file"                        # noqa: E731
    given = {"path": "/tmp/x", "content": "hi"}
    assert nomodel.run_tool(MENU, "write_file", no_ask, execute, gate, lambda n, a: False, given) == \
        "declined — nothing was run"
    assert calls == []
    assert nomodel.run_tool(MENU, "write_file", no_ask, execute, gate, lambda n, a: True, given) == "ran write_file"
    assert nomodel.run_tool(MENU, "write_file", no_ask, execute, gate, None, given) == "declined — nothing was run"
    assert nomodel.run_tool(MENU, "memory", no_ask, execute, gate, lambda n, a: pytest.fail("asked y/N")) == "ran ops_memory"


def test_handle_runs_tools_and_searches_notes_for_anything_else():
    calls, execute = recorder()
    assert nomodel.handle("1", MENU, no_ask, execute) == "ran ops_memory"
    assert nomodel.handle("ping host=example.com count=1", MENU, no_ask, execute) == "ran netdiag_ping"
    assert nomodel.handle("how do I restart dns", MENU, no_ask, execute) == "ran search_kb"
    assert nomodel.handle("ping is failing to the gateway", MENU, no_ask, execute) == "ran search_kb"   # a sentence
    assert calls == [("ops_memory", {}), ("netdiag_ping", {"host": "example.com", "count": 1}),
                     ("search_kb", {"query": "how do I restart dns"}),
                     ("search_kb", {"query": "ping is failing to the gateway"})]
    assert nomodel.handle("   ", MENU, no_ask, execute) == ""
    assert "not on this menu" in nomodel.handle("why", MENU[:2], no_ask, execute)


def test_parse_kv():
    assert nomodel.parse_kv(["a=1", "url=http://x/?q=1"]) == {"a": "1", "url": "http://x/?q=1"}
    with pytest.raises(nomodel.Cancelled, match="'oops' is not name=value"):
        nomodel.parse_kv(["oops"])


# ---- wired into the CLI: real menu, real executor, no model anywhere ----

@pytest.fixture()
def no_network(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("contacted a model"))


def test_cli_no_model_one_shot_searches_notes_and_runs_tools(no_network, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["loyd", "--no-model", "deploy", "runbook"])
    cli.main()
    cap = capsys.readouterr()
    assert "NO MODEL" in cap.err and "kb/" in cap.out
    monkeypatch.setattr("sys.argv", ["loyd", "--no-model", "search_kb", "query=tokyo7"])
    cli.main()
    assert "kb/" in capsys.readouterr().out


def test_cli_no_model_loop(no_network, monkeypatch, capsys):
    typed = iter(["/menu", "/local hi", "read_file path=/definitely/not/here", "/run 999", "", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr("sys.argv", ["loyd", "--no-model"])
    cli.main()
    out = capsys.readouterr().out
    assert out.count("  1  run_shell") == 2                              # shown at start and on /menu
    assert "/local needs a model" in out
    assert "/definitely/not/here" in out                                 # read_file really ran (and said so)
    assert "no tool number 999" in out


def test_cli_no_model_env_switch(no_network, monkeypatch, capsys):
    monkeypatch.setenv("LOYD_NO_MODEL", "1")
    monkeypatch.setattr("sys.argv", ["loyd", "search_kb", "query=deploy"])
    cli.main()
    assert "NO MODEL" in capsys.readouterr().err


def test_cli_run_and_menu_slash_commands(monkeypatch, capsys):
    sess = cli.Session("m", "http://127.0.0.1:9", "claude-test", 4)
    cli.handle_slash("/menu", sess)
    assert "  1  run_shell" in capsys.readouterr().out
    cli.handle_slash("/run search_kb query=deploy", sess)
    assert "kb/" in capsys.readouterr().out
    cli.handle_slash("/run", sess)
    assert "usage: /run" in capsys.readouterr().out
    cli.handle_slash("/run search_kb deploy", sess)                       # not name=value
    assert "is not name=value" in capsys.readouterr().out


def test_cli_write_tool_by_hand_asks_and_respects_no(monkeypatch, capsys, tmp_path):
    target = tmp_path / "f.txt"
    asked = []
    monkeypatch.setattr(cli, "confirm_write", lambda n, a: asked.append(n) or False)
    out = cli.run_by_hand(f"write_file path={target} content=hi")
    assert out == "declined — nothing was run" and asked == ["write_file"] and not target.exists()


def test_cli_ctrl_c_in_a_question_cancels_the_tool(monkeypatch):
    def boom(prompt=""):
        raise KeyboardInterrupt
    monkeypatch.setattr("builtins.input", boom)
    assert cli.run_by_hand("read_file") == "cancelled: cancelled"
