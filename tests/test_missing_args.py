"""A tool call that leaves required arguments out never runs: one clear reply for every
tool and every caller, naming all of them."""
import pytest

import loyd_core
import tools
from loyd_core import missing_args_message, missing_required

PORT = {"name": "netdiag_port", "parameters": {"type": "object", "required": ["host", "port"], "properties": {
    "host": {"type": "string", "description": "hostname or IP address"},
    "port": {"type": "integer", "description": "TCP port"}}}}


def test_missing_required():
    assert missing_required(PORT, {}) == ["host", "port"]
    assert missing_required(PORT, {"host": "example.com"}) == ["port"]
    assert missing_required(PORT, {"host": "  ", "port": None}) == ["host", "port"]
    assert missing_required(PORT, {"host": "h", "port": 0}) == []                  # 0 is a value
    assert missing_required(PORT, {"host": "h", "port": 443, "extra": 1}) == []
    assert missing_required(PORT, "not a dict") == ["host", "port"]
    assert missing_required(None, {}) == [] and missing_required({"name": "x"}, {}) == []
    write = {"name": "write_file", "parameters": {"required": ["path", "content"]}}
    assert missing_required(write, {"path": "/x", "content": ""}) == []            # an empty file is valid
    assert missing_required(write, {"path": "", "content": ""}) == ["path"]


def test_message_names_every_argument_and_says_what_to_do():
    m = missing_args_message(PORT, ["host", "port"])
    assert m.startswith("ERROR: netdiag_port was called without required arguments: ")
    assert "host (hostname or IP address); port (TCP port)" in m
    assert "Nothing was run" in m and "Call it again with host, port filled in" in m
    assert "without a required argument: port (TCP port)" in missing_args_message(PORT, ["port"])
    bare = {"name": "t", "parameters": {"required": ["x"], "properties": {}}}
    assert "argument: x." in missing_args_message(bare, ["x"])


def test_execute_tool_refuses_before_running(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setitem(tools._IMPL, "search_kb", lambda a, ro: ran.append(a) or "ran")
    monkeypatch.setitem(tools._IMPL, "get_container_status", lambda a, ro: ran.append(a) or "ran")
    out = tools.execute_tool("search_kb", {})
    assert out.startswith("ERROR: search_kb was called without a required argument: query") and ran == []
    assert tools.execute_tool("get_container_status", {"name": " "}).startswith("ERROR: get_container_status was called")
    assert ran == []
    assert tools.execute_tool("search_kb", {"query": "deploy"}) == "ran" and ran == [{"query": "deploy"}]


def test_denials_still_come_first():
    out = tools.execute_tool("write_file", {}, actor="mcp:mate", readonly=True)
    assert out.startswith("DENIED")                                                # not a hint about its arguments
    assert tools.execute_tool("no_such_tool", {}).startswith("ERROR: unknown tool")
    assert "must be an object" in tools.execute_tool("search_kb", "query")


def test_write_file_empty_content_is_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "_REMOTE", "")
    target = tmp_path / "empty.txt"
    out = tools.execute_tool("write_file", {"path": str(target), "content": ""})
    assert "called without" not in out and target.exists() and target.read_text() == ""


def test_refusal_is_audited_as_an_error(monkeypatch, tmp_path):
    import audit
    monkeypatch.setenv("LOYD_AUDIT_LOG", str(tmp_path / "a.jsonl"))
    tools.execute_tool("read_file", {}, actor="cli:t")
    rec = audit.tail(1)[0]
    assert (rec["tool"], rec["outcome"], rec["actor"]) == ("read_file", "error", "cli:t")


def test_every_tool_with_required_arguments_refuses_an_empty_call():
    checked = 0
    for s in tools.TOOL_SCHEMAS:
        fn = s["function"]
        need = (fn.get("parameters") or {}).get("required") or []
        if not need or fn["name"] in tools.WRITE_TOOLS or fn["name"] in tools.MISSING_TOOLS:
            continue
        out = tools.execute_tool(fn["name"], {})
        assert out.startswith(f"ERROR: {fn['name']} was called without"), fn["name"]
        for arg in need:
            assert arg in out, (fn["name"], arg)
        checked += 1
    assert checked >= 5


def test_the_agent_loop_recovers_after_the_refusal():
    """The case from the eval: a port check repeated with no arguments. The model sees the
    refusal, then makes a proper call and answers."""
    ran = []

    def execute(name, args):
        gaps = missing_required(PORT if name == "netdiag_port" else None, args)
        if gaps:
            return missing_args_message(PORT, gaps)
        ran.append((name, args))
        return "CLOSED (connection refused)" if name == "netdiag_port" else "3 received, 0% packet loss"

    def call(name, **args):
        return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}
    replies = iter([call("netdiag_port", host="192.168.1.20", port=5432), call("netdiag_port"),
                    call("netdiag_ping", host="192.168.1.20"), {"content": "Port closed; the host is up."}])
    seen = []
    agent = loyd_core.LoydAgent(execute=execute, tool_schemas=[{"type": "function", "function": PORT}])
    agent._chat = lambda messages, tools=None: (seen.append(messages[-1]) or next(replies), 0.0)
    assert agent.run("is 5432 open on .20, and is the host up?") == "Port closed; the host is up."
    assert ran == [("netdiag_port", {"host": "192.168.1.20", "port": 5432}), ("netdiag_ping", {"host": "192.168.1.20"})]
    assert any("called without required arguments: host" in (m.get("content") or "") for m in seen)
    assert agent.last_outcome == "final"
