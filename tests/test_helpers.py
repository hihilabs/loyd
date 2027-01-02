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
if "--help" in sys.argv:
    print(os.environ.get("HIHI_HELP", "--standalone"))
    sys.exit()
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


def test_opencode_gets_no_tools_and_a_server_of_its_own(box, monkeypatch, tmp_path):
    monkeypatch.setenv("HIHI_SAYS", json.dumps([{"type": "text", "part": {"text": "Here."}}]))
    assert box.call(op="ask", who="opencode", prompt="q")[-1] == {"kind": "answer", "text": "Here."}
    saw = box.saw()
    assert saw["argv"] == ["run", "--standalone", "--format", "json", "-m", "opencode/big-pickle"]
    assert saw["cwd"] == os.path.realpath(tmp_path / "work") and not os.listdir(saw["cwd"])
    assert json.loads(saw["env"]["OPENCODE_CONFIG_CONTENT"])["permissions"] == \
        [{"action": "*", "resource": "*", "effect": "deny"}]
    assert json.loads(saw["env"]["OPENCODE_PERMISSION"]) == {"*": "deny"}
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


# ── three ways, and Loyd asking by himself ───────────────────────────────────

THREE = """#!%s
import json, os, sys
if "--help" in sys.argv:
    sys.exit()
model = sys.argv[sys.argv.index("-m") + 1]
saw = {"argv": sys.argv[1:], "stdin": sys.stdin.read(), "env": dict(os.environ)}
json.dump(saw, open(os.path.join(os.environ["HIHI_THREE_SAW"], model.replace("/", "_")), "w"))
if model == "opencode-go/expired":
    print(json.dumps({"type": "error", "error": {"data": {"message": "This API key has expired."}}}))
else:
    print(json.dumps({"type": "text", "part": {"text": "from " + model}}))
"""
WAYS = "opencode-go/expired|ollama/a:1,opencode-go/b,opencode-go/c"


@pytest.fixture
def three(box, monkeypatch, tmp_path):
    fake = tmp_path / "three"
    fake.write_text(THREE % sys.executable)
    fake.chmod(0o755)
    (tmp_path / "saw3").mkdir()
    for k, v in {"HIHI_OPENCODE": str(fake), "HIHI_THREE_SAW": str(tmp_path / "saw3"), "HIHI_OPENCODE_THREE": WAYS,
                 "LOYD_GUI_HELPERS": box.path}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(gui.AutoHelp, "when", [])
    box.each = lambda: {f.name: json.loads(f.read_text()) for f in (tmp_path / "saw3").iterdir()}
    return box


def test_three_ways_each_on_its_own_with_a_fallback(three):
    got = {e["name"]: e["text"] for e in three.call(op="ask", who="three", prompt="q")}
    assert got == {m: f"from {m}" for m in ("ollama/a:1", "opencode-go/b", "opencode-go/c")}
    each = three.each()
    assert {s["stdin"] for s in each.values()} == {"q"}                  # none sees another's answer
    assert len({s["env"]["XDG_DATA_HOME"] for s in each.values()}) == 4  # one database each
    assert not [s for s in each.values() if os.path.exists(s["env"]["XDG_DATA_HOME"])]
    for s in each.values():                                              # OpenCode 1.x's own words for "no tools"
        config = json.loads(s["env"]["OPENCODE_CONFIG_CONTENT"])
        assert config["permission"] == {"*": "deny"} and "permissions" not in config
        assert "--standalone" not in s["argv"] and "OPENAI_API_KEY" not in s["env"]
    local = json.loads(each["ollama_a:1"]["env"]["OPENCODE_CONFIG_CONTENT"])
    assert local["small_model"] == "ollama/a:1"                          # a local try stays local


def test_three_ways_is_off_until_set_and_drops_metered_models(box, monkeypatch):
    assert box.call(op="ask", who="three", prompt="q")[0]["kind"] == "error"
    monkeypatch.setenv("HIHI_OPENCODE_THREE", "openai/gpt-5,anthropic/x,opencode-go/b,opencode-go/c")
    assert helpers.three_ways() == [["opencode-go/b"], ["opencode-go/c"]]


def test_only_the_named_helpers_are_offered_or_answer(three, monkeypatch):
    monkeypatch.setenv("HIHI_HELPERS_ONLY", "three")
    assert [h["id"] for h in three.call(op="list")[0]["helpers"]] == ["three"]
    assert three.call(op="ask", who="claude", prompt="q")[0]["kind"] == "error"


def stuck(monkeypatch, outcome, said, operator=True, pick="2"):
    monkeypatch.setattr(gui.ideas, "ask_model", lambda system, text: (pick, "m"))
    out = []
    chat = gui.Chat({"user": "owner", "operator": operator}, out.append)
    chat.said = said
    try:
        chat.help_if_stuck(outcome, "why is the sky blue?")
    finally:
        chat.close()
    return out


@pytest.mark.parametrize("outcome,said", [("step_limit", "Hmm."), ("empty", ""), ("error", ""),
                                          ("final", "Sorry, I don't know."), ("final", "I can\u2019t figure that out.")])
def test_stuck_loyd_asks_three_ways_and_picks(three, monkeypatch, outcome, said):
    monkeypatch.setenv("LOYD_AUTO_HELP", "three")
    out = stuck(monkeypatch, outcome, said)
    tries = [e["text"] for e in out if e["kind"] == "result"]
    assert len(tries) == 3
    assert out[-1]["kind"] == "answer" and out[-1]["text"] == tries[1] and out[-1]["by"].startswith("OpenCode (")
    for s in three.each().values():
        assert "why is the sky blue?" in s["stdin"]


@pytest.mark.parametrize("setting,outcome,said,operator", [
    ("", "empty", "", True),                                             # off unless turned on
    ("three", "final", "Because of scattering.", True),
    ("three", "final", "I can't carry out the task, only record it.", True),
    ("three", "empty", "", False)])                                      # a viewer can't spend the plan
def test_he_does_not_ask_otherwise(three, monkeypatch, setting, outcome, said, operator):
    monkeypatch.setenv("LOYD_AUTO_HELP", setting)
    assert stuck(monkeypatch, outcome, said, operator) == [] and not three.each()


def test_he_asks_only_so_often(three, monkeypatch):
    monkeypatch.setenv("LOYD_AUTO_HELP", "three")
    monkeypatch.setattr(gui, "AUTO_HELP_AN_HOUR", 1)
    assert stuck(monkeypatch, "empty", "") and stuck(monkeypatch, "empty", "") == []


def test_a_secret_in_the_question_is_not_sent(monkeypatch):
    monkeypatch.setenv("LOYD_MCP_TOKENS", "me:o:abcdef0123456789abcdef")
    assert "abcdef0123456789abcdef" not in gui.stuck_prompt("is abcdef0123456789abcdef a good token?", "")


def test_a_useless_pick_falls_back_to_the_first(monkeypatch):
    for said in ("none", "9", ""):
        monkeypatch.setattr(gui.ideas, "ask_model", lambda system, text, said=said: (said, "m"))
        assert gui.pick_best("q", [("a", "x"), ("b", "y")]) == 0


def test_a_hosted_copy_has_helpers_only_when_its_owner_says_so(three, monkeypatch):
    monkeypatch.setattr(gui.tools, "HOSTED", True)
    assert gui.helpers() == []
    monkeypatch.setenv("LOYD_HOSTED_HELPERS", "on")
    assert "three" in {h["id"] for h in gui.helpers()}


def test_the_helper_lists_the_tailscale_machines_without_changing_anything(tmp_path, monkeypatch):
    """{"op":"tailnet"}: names, addresses and whose, read with `tailscale status --json` (nearby.py)."""
    saw = tmp_path / "saw"
    fake = tmp_path / "tailscale"
    fake.write_text("#!%s\nimport json, sys\nopen(%r, 'w').write(' '.join(sys.argv[1:]))\n"
                    "print(json.dumps({'Self': {'DNSName': 'box.tail1.ts.net.', 'UserID': 7, 'PublicKey': 'nodekey:x',\n"
                    "  'TailscaleIPs': ['100.64.0.1']}, 'Peer': {'k': {'DNSName': 'tokyo7.tail1.ts.net.', 'UserID': 7,\n"
                    "  'Online': True, 'Addrs': ['1.2.3.4:41641']}}, 'User': {'7': {'LoginName': 'b@example.com',\n"
                    "  'DisplayName': 'binsky', 'ProfilePicURL': 'x'}}, 'AuthURL': 'secret'}))\n" % (sys.executable, str(saw)))
    fake.chmod(0o755)
    monkeypatch.setattr(helpers.shutil, "which", lambda name: str(fake) if name == "tailscale" else None)
    got = helpers.tailnet()
    assert saw.read_text() == "status --json"
    assert got == {"Self": {"DNSName": "box.tail1.ts.net.", "UserID": 7, "TailscaleIPs": ["100.64.0.1"]},
                   "Peer": [{"DNSName": "tokyo7.tail1.ts.net.", "UserID": 7, "Online": True}],
                   "User": {"7": {"LoginName": "b@example.com", "DisplayName": "binsky"}}}
    import nearby
    assert [m["short"] for m in nearby.machines(got)] == ["box", "tokyo7"]
    fake.write_text("#!/bin/sh\nexit 1\n")
    assert helpers.tailnet() is None
