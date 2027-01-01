"""hihilabs brain tools passed through Loyd (hihibrain.py): discovery, calls, failure modes, wiring."""
import importlib
import json
import os
import sys

import pytest

import hihibrain

FAKE = [sys.executable, os.path.join(os.path.dirname(__file__), "fake_brain_door.py")]


def test_unset_means_no_tools(monkeypatch):
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    assert hihibrain.discover() == []
    assert hihibrain.call("project_brief", {"project_id": 50}).startswith("ERROR: hihilabs brain tools are not configured")


def test_discover_takes_hihilabs_own_schemas_and_only_allowed_tools():
    got = hihibrain.discover(FAKE)
    assert [t["function"]["name"] for t in got] == ["project_brief", "create_project_memory", "log_handoff", "create_task",
                                                         "calendar_agenda", "project_admin", "give_to_loyd"]  # arm_paid_api, update_task, set_reminder never offered
    f = got[0]["function"]
    assert f["description"].startswith("[hihilabs] ") and f["parameters"]["required"] == ["project_id"]


def test_call_passes_arguments_and_returns_the_text():
    out = json.loads(hihibrain.call("project_brief", {"project_id": 50}, FAKE))
    assert out == {"tool": "project_brief", "args": {"project_id": 50}}
    assert hihibrain.call("arm_paid_api", {}, FAKE) == "ERROR: 'arm_paid_api' is not a hihilabs brain tool."
    assert hihibrain.call("log_handoff", {"boom": True}, FAKE) == "ERROR: project_id is required"


def test_a_dead_or_silent_door_is_an_error_string_never_an_exception(monkeypatch):
    assert hihibrain.call("project_brief", {}, ["/nonexistent/door"]).startswith("ERROR: could not start")
    assert hihibrain.call("project_brief", {}, [sys.executable, "-c", "print('not json')"]).startswith("ERROR: hihilabs gave no answer")
    monkeypatch.setenv("LOYD_BRAIN_TIMEOUT", "5")
    assert "did not answer within 5 s" in hihibrain.call("project_brief", {}, [sys.executable, "-c", "import time; time.sleep(30)"])
    assert hihibrain.discover(["/nonexistent/door"]) == []                              # Loyd still starts


def test_tools_installs_them_for_read_only_users_too_and_audits(monkeypatch, tmp_path):
    monkeypatch.setenv("LOYD_BRAIN_CMD", " ".join(FAKE))
    monkeypatch.setenv("LOYD_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    for m in ("tools", "audit"):
        sys.modules.pop(m, None)
    tools = importlib.import_module("tools")
    try:
        assert tools.BRAIN_TOOLS == ["project_brief", "create_project_memory", "log_handoff", "create_task", "calendar_agenda",
                                     "project_admin", "give_to_loyd"]
        assert not (set(tools.BRAIN_TOOLS) & (tools.WRITE_TOOLS | tools.OPERATOR_TOOLS))   # notes are for everyone
        out = tools.execute_tool("log_handoff", {"project_id": 50, "title": "x"}, actor="mcp:geoff", readonly=True)
        assert json.loads(out)["tool"] == "log_handoff"
        denied = tools.execute_tool("create_project_memory", {"project_id": 50, "title": "stop: halt all work", "content": "x"}, actor="mcp:geoff", readonly=True)
        assert denied.startswith("DENIED: a hard stop")                                       # read-only cannot plant a stop
        filed = tools.execute_tool("create_task", {"project_id": 50, "title": "Deep links", "focus": "next"}, actor="mcp:andrew", readonly=True)
        assert json.loads(filed) == {"tool": "create_task", "args": {"project_id": 50, "title": "Deep links", "focus": "next"}}  # "task it" from a phone chat
        day = tools.execute_tool("calendar_agenda", {"days": 7}, actor="mcp:andrew", readonly=True)
        assert json.loads(day) == {"tool": "calendar_agenda", "args": {"days": 7}}           # Claude sees the day, read-only too
        args = {"project_id": 3, "status": "archived", "decided_by": "Andrew, call 2026-12-14"}
        no = tools.execute_tool("project_admin", args, actor="mcp:geoff", readonly=True)
        assert no.startswith("DENIED: project_admin")                                         # changes real records: operators only
        yes = tools.execute_tool("project_admin", args, actor="mcp:andrew", readonly=False)
        assert json.loads(yes) == {"tool": "project_admin", "args": args}
        assert "read_file" in tools._IMPL                                                   # Loyd's own tools untouched
    finally:
        monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
        sys.modules.pop("tools", None)


def test_rules_reach_every_client_on_connect_only_in_the_hive(monkeypatch):
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    assert hihibrain.rules() is None                                # a standalone box has no hihi to point at
    monkeypatch.setenv("LOYD_BRAIN_CMD", " ".join(FAKE))
    rules = hihibrain.rules()
    for tool in ("list_projects", "project_brief", "create_project_memory", "log_handoff"):
        assert tool in rules[:512] and tool in hihibrain.ALLOWED    # some clients read only the start
    monkeypatch.setattr(hihibrain, "RULES_FILE", "/nonexistent/hihi_rules.md")
    assert hihibrain.rules() is None                                # Loyd still starts


def test_the_mcp_server_sends_the_rules(monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.setenv("LOYD_BRAIN_CMD", " ".join(FAKE))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "a:o:test-token")
    import loyd_mcp
    try:
        mod = importlib.reload(loyd_mcp)
        assert mod.server.create_initialization_options().instructions == hihibrain.rules()
    finally:
        monkeypatch.undo()
        importlib.reload(loyd_mcp)


def test_shared_memory_writes_wait_for_a_person(monkeypatch):
    import cli
    import hihibrain
    monkeypatch.setattr(cli, "HIVE", True)
    assert all(cli.should_confirm(n, {}) for n in hihibrain.WRITES)
    assert not cli.should_confirm("project_brief", {"project_id": 1})
    monkeypatch.setattr(cli, "HIVE", False)
    assert not cli.should_confirm("create_project_memory", {})


def test_the_chat_line_is_its_own_verb_and_never_a_tool(tmp_path):
    import pytest
    door = tmp_path / "door.py"
    door.write_text("import json,os,sys\nd=json.loads(sys.stdin.readline())\nprint('noise')\n"
                    "if d.get('no'): print(json.dumps({'error':'Project not found'})); sys.exit(0)\n"
                    "if d.get('old'): print(json.dumps({'error':'unknown verb'})); sys.exit(2)\n"
                    "print(json.dumps({'argv':sys.argv[1:],'env':os.environ['SSH_ORIGINAL_COMMAND'],'got':d}))\n")
    cmd = [sys.executable, str(door), "mcp"]
    assert hihibrain.chats("load", {"project_id": 1}, cmd) == {"argv": ["chat", "load"], "env": "chat load", "got": {"project_id": 1}}
    with pytest.raises(PermissionError, match="Project not found"):
        hihibrain.chats("load", {"no": 1}, cmd)
    with pytest.raises(RuntimeError, match="unknown verb"):
        hihibrain.chats("load", {"old": 1}, cmd)
    with pytest.raises(RuntimeError):
        hihibrain.chats("load", {}, ["/nonexistent/door", "mcp"])
    assert not [n for n in hihibrain.ALLOWED if "chat" in n]


def test_the_local_model_gets_a_short_project_list():
    rows = [{"id": i, "name": f"P{i}", "url": f"https://x/{i}", "client": "C" if i % 2 else "", "status": st,
             "parent_id": 50 if i > 1 else None, "hourly_rate": 150.0, "total_hours": 3.5, "unbilled_hours": 3.5,
             "tasks_total": 9, "tasks_todo": 4, "tasks_doing": 1, "tasks_blocked": 2, "tasks_archived": 2}
            for i, st in enumerate(["active"] * 30 + ["archived"] * 60 + ["paused"])]
    full = json.dumps({"projects": rows})
    short = hihibrain.for_small_model("list_projects", {}, full)
    assert len(short) < len(full) / 8
    lines = short.splitlines()
    assert lines[0].startswith("31 projects (active and paused; 60 done or archived left out")
    assert lines[1] == "0 | P0 | - | 4, 1, 2 | -" and lines[-1].endswith("| paused")
    assert "150" not in short and "https" not in short                       # no rates, hours or links
    asked = hihibrain.for_small_model("list_projects", {"status": "archived"}, json.dumps({"projects": rows[30:90]}))
    assert asked.startswith("60 projects.")
    for same in ("ERROR: hihilabs refused the call", "not json", '{"other": 1}'):
        assert hihibrain.for_small_model("list_projects", {}, same) == same
    assert hihibrain.for_small_model("project_brief", {}, full) == full


def test_moving_a_task_is_for_operators_and_asks_first(monkeypatch):
    # 2027-01-01 binsky on the Pixel: "No way to complete / alt task on tap". The window's task
    # buttons move one Hi Hi task's status; update_task itself stays off the door.
    assert "move_task" in hihibrain.ALLOWED and "update_task" not in hihibrain.ALLOWED
    assert "move_task" in hihibrain.OPERATOR_ONLY and "move_task" in hihibrain.WRITES
    monkeypatch.setattr(hihibrain, "call", lambda name, args, cmd=None: "moved")
    assert hihibrain._guarded("move_task", {"task_id": 1, "status": "done"}, True).startswith("DENIED: move_task changes a task")
    assert hihibrain._guarded("move_task", {"task_id": 1, "status": "done"}, False) == "moved"
