"""Claude Code and OpenCode as stand-ins: deploy/desktop/hihi-helpers on the computer, and the
window that talks to it. Both programs are faked with small scripts that write down how they
were started."""
import importlib.machinery
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading

import pytest

import gui

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_loader = importlib.machinery.SourceFileLoader("hihi_helpers", os.path.join(ROOT, "deploy", "desktop", "hihi-helpers"))
helpers = importlib.util.module_from_spec(importlib.util.spec_from_loader("hihi_helpers", _loader))
_was, sys.dont_write_bytecode = sys.dont_write_bytecode, True     # deploy/desktop holds files only
_loader.exec_module(helpers)
sys.dont_write_bytecode = _was

FAKE = """#!%s
import json, os, sys, time
json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": sys.stdin.read(), "env": dict(os.environ)},
          open(os.environ["HIHI_SAW"], "w"))
if os.environ.get("HIHI_SLEEP"):
    open(os.environ["HIHI_SAW"] + ".pid", "w").write(str(os.getpid()))
    time.sleep(60)
for line in json.loads(os.environ["HIHI_SAYS"]):
    print(line if isinstance(line, str) else json.dumps(line), flush=True)
"""

CLAUDE_SAYS = [
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "a.txt"}}]}},
    {"type": "result", "subtype": "success", "result": "It is in a.txt."},
]


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A computer with both programs and a helper serving on a socket."""
    fake = tmp_path / "fake"
    fake.write_text(FAKE % sys.executable)
    fake.chmod(0o755)
    docs = tmp_path / "docs"
    docs.mkdir()
    short = tempfile.mkdtemp(prefix="hh")               # a unix socket path has to be short
    sock = os.path.join(short, "s")
    for k, v in {"HIHI_HOME": str(tmp_path), "HIHI_HELPERS_DIR": str(docs), "HIHI_CLAUDE": str(fake),
                 "HIHI_OPENCODE": str(fake), "HIHI_SAW": str(tmp_path / "saw"), "HIHI_SAYS": json.dumps(CLAUDE_SAYS),
                 "ANTHROPIC_API_KEY": "sk-metered", "ANTHROPIC_BASE_URL": "http://elsewhere",
                 "CLAUDE_CODE_USE_BEDROCK": "1", "OPENAI_API_KEY": "sk-metered"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(helpers, "HIHI_HOME", str(tmp_path))
    monkeypatch.delenv("HIHI_OPENCODE_MODEL", raising=False)
    srv = helpers.listen(sock)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()

    class Box:
        path, folder = sock, str(docs)

        def saw(self):
            return json.loads((tmp_path / "saw").read_text())

        def call(self, **req):
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(20)
                s.connect(sock)
                s.sendall(json.dumps(req).encode() + b"\n")
                with s.makefile("rb") as f:
                    return [json.loads(line) for line in f]
    yield Box()
    srv.shutdown()
    srv.server_close()


def test_socket_is_the_owners_alone_and_one_server_only(box):
    assert os.stat(box.path).st_mode & 0o077 == 0
    assert helpers.listen(box.path) is None


def test_lists_both(box):
    assert [h["id"] for h in box.call(op="list")[0]["helpers"]] == ["claude", "opencode"]


def test_claude_may_look_and_nothing_else_and_never_bills_an_api(box):
    events = box.call(op="ask", who="claude", prompt="where is it?")
    assert events == [{"kind": "tool", "name": "Read", "args": {"file_path": "a.txt"}},
                      {"kind": "answer", "text": "It is in a.txt."}]
    saw = box.saw()
    argv = saw["argv"]
    assert saw["stdin"] == "where is it?" and "where is it?" not in argv
    assert saw["cwd"] == os.path.realpath(box.folder)
    assert "--restricted" in argv and "--strict-mcp-config" in argv
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
    assert not {"--dangerously-skip-permissions", "--mcp-config", "--allowedTools"} & set(argv)
    assert not [k for k in saw["env"] if k.startswith(("ANTHROPIC_", "OPENAI_", "CLAUDE_CODE_USE_"))]


def test_opencode_denies_all_but_reading(box, monkeypatch):
    monkeypatch.setenv("HIHI_SAYS", json.dumps([
        {"type": "tool_use", "part": {"tool": "read", "state": {"input": {"filePath": "a"}}}},
        {"type": "text", "part": {"text": "Found it."}}]))
    events = box.call(op="ask", who="opencode", prompt="q")
    assert events[-1] == {"kind": "answer", "text": "Found it."}
    saw = box.saw()
    assert saw["argv"] == ["run", "--format", "json", "-m", "opencode/big-pickle"]
    rules = json.loads(saw["env"]["OPENCODE_CONFIG_CONTENT"])["permissions"]
    assert rules[0] == {"action": "*", "resource": "*", "effect": "deny"}
    assert {r["action"] for r in rules if r["effect"] == "allow"} == {"read", "glob", "grep"}
    assert json.loads(saw["env"]["OPENCODE_PERMISSION"])["*"] == "deny"
    assert "OPENAI_API_KEY" not in saw["env"]


@pytest.mark.parametrize("model", ["anthropic/claude-fable-5", "openai/gpt-5", "opencode/claude-opus",
                                   "openrouter/x-free"])
def test_a_metered_opencode_model_is_refused(box, monkeypatch, model):
    monkeypatch.setenv("HIHI_OPENCODE_MODEL", model)
    assert [h["id"] for h in box.call(op="list")[0]["helpers"]] == ["claude"]
    events = box.call(op="ask", who="opencode", prompt="q")
    assert events[0]["kind"] == "error" and "bill" in events[0]["text"]
    assert not os.path.exists(os.environ["HIHI_SAW"])


def test_a_limit_or_a_crash_is_said_in_words(box, monkeypatch):
    monkeypatch.setenv("HIHI_SAYS", json.dumps([{"type": "result", "subtype": "success", "is_error": True,
                                                 "result": "You've hit your weekly limit"}]))
    assert box.call(op="ask", who="claude", prompt="q")[-1] == \
        {"kind": "error", "text": "Claude: You've hit your weekly limit"}
    monkeypatch.setenv("HIHI_SAYS", "[]")
    assert "no answer" in box.call(op="ask", who="claude", prompt="q")[-1]["text"]


def test_never_the_whole_home(monkeypatch, tmp_path):
    monkeypatch.setattr(helpers, "HIHI_HOME", str(tmp_path))
    for bad in ("~", "/", str(tmp_path / "missing")):
        monkeypatch.setenv("HIHI_HELPERS_DIR", bad)
        assert helpers.folder() == str(tmp_path / "work")


def test_hanging_up_stops_the_run(box, monkeypatch):
    monkeypatch.setenv("HIHI_SLEEP", "1")
    pidfile = os.environ["HIHI_SAW"] + ".pid"
    s = socket.socket(socket.AF_UNIX)
    s.connect(box.path)
    s.sendall(b'{"op":"ask","who":"claude","prompt":"q"}\n')
    for _ in range(200):
        if os.path.exists(pidfile) and open(pidfile).read():
            break
        threading.Event().wait(0.05)
    pid = int(open(pidfile).read())
    s.close()
    for _ in range(200):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        threading.Event().wait(0.05)
    pytest.fail("the run was left going")


# ── the window's side ────────────────────────────────────────────────────────

def ask_through_window(ident, who="claude", history=()):
    said = []
    chat = gui.Chat(ident, said.append)
    try:
        chat.run_helper(who, gui.Local(), None, "why did it fail?", list(history))
    finally:
        chat.close()
    return said


def test_window_hands_over_what_loyd_tried(box, monkeypatch):
    monkeypatch.setenv("LOYD_GUI_HELPERS", box.path)
    assert [h["id"] for h in gui.helpers()] == ["claude", "opencode"]
    said = ask_through_window({"user": "owner", "operator": True},
                              history=[{"q": "check the disk", "a": "", "by": "Loyd", "steps": ["df: 99% full"]}])
    assert [e["kind"] for e in said] == ["tool", "answer"]
    prompt = box.saw()["stdin"]
    assert "check the disk" in prompt and "df: 99% full" in prompt and "it failed" in prompt
    assert prompt.endswith("why did it fail?")


def test_window_without_a_helper_offers_nobody(monkeypatch, tmp_path):
    monkeypatch.delenv("LOYD_GUI_HELPERS", raising=False)
    assert gui.helpers() == []
    monkeypatch.setenv("LOYD_GUI_HELPERS", str(tmp_path / "nothing"))
    assert gui.helpers() == []
    assert ask_through_window({"user": "owner", "operator": True})[-1]["kind"] == "error"
