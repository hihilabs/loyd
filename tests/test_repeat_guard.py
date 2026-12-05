"""Small-model double tool call: after a repeated (near-identical) call the next step
gets no tools, so the model has to answer. Against a fake ollama server."""
import pytest

from loyd_core import LoydAgent, _call_key
from test_brain import FakeOllama


@pytest.fixture
def ollama():
    made = []

    def make(replies):
        made.append(FakeOllama(replies))
        return made[-1]
    yield make
    for f in made:
        f.close()


def _call(name, **args):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def test_call_key_treats_near_identical_calls_as_one():
    k = _call_key("run_shell", {"command": "df -h"})
    assert k == _call_key("run_shell", {"command": "  df   -h "})
    assert k == _call_key("run_shell", {"command": "df -h", "note": "", "x": None})
    assert _call_key("job_output", {"lines": 50}) == _call_key("job_output", {"lines": "50"})
    assert k != _call_key("run_shell", {"command": "df -H"})          # case matters
    assert k != _call_key("run_shell", {"command": "df -h /mnt"})
    assert k != _call_key("read_file", {"command": "df -h"})
    assert _call_key("ops_memory", None) == _call_key("ops_memory", {})


def test_exact_repeat_runs_once_then_tools_are_dropped(ollama):
    o = ollama([_call("ops_memory"), _call("ops_memory"), {"content": "RAM is fine"}])
    ran, events = [], []
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: ran.append(n) or "64 GB free",
                  tool_schemas=[{"type": "function", "function": {"name": "ops_memory"}}],
                  on_event=lambda kind, data: events.append((kind, data)))
    assert a.run("how is memory?") == "RAM is fine"
    assert ran == ["ops_memory"]                                       # the repeat was served from cache
    assert [r["tools"] != [] for r in o.requests] == [True, True, False]
    assert a.last_outcome == "final"
    assert [d["repeat"] for k, d in events if k == "tool_result"] == [False, True]
    assert "ALREADY run this call" in o.requests[-1]["messages"][-1]["content"]


def test_near_identical_repeat_counts(ollama):
    o = ollama([_call("run_shell", command="df -h"), _call("run_shell", command=" df  -h "),
                {"content": "disk is 71% full"}])
    ran = []
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: ran.append(args) or "71%")
    assert a.run("disk?") == "disk is 71% full"
    assert len(ran) == 1 and o.requests[-1]["tools"] == []


def test_different_calls_keep_their_tools(ollama):
    o = ollama([_call("ops_memory"), _call("ops_disk_usage"), {"content": "both fine"}])
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: "ok",
                  tool_schemas=[{"type": "function", "function": {"name": "ops_memory"}}])
    assert a.run("q") == "both fine"
    assert all(r["tools"] for r in o.requests)
    assert a.last_outcome == "final"


def test_still_calling_a_tool_as_text_after_the_repeat_is_not_final(ollama):
    stuck = {"content": '{"name": "ops_memory", "arguments": {}}'}
    o = ollama([_call("ops_memory"), _call("ops_memory"), stuck])
    ran = []
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: ran.append(n) or "ok", max_iters=8)
    a.run("q")
    assert ran == ["ops_memory"]                                       # never ran a third time
    assert len(o.requests) == 3                                        # and the loop stopped
    assert a.last_outcome == "step_limit"                              # so the router escalates


def test_empty_answer_after_the_repeat_is_empty(ollama):
    o = ollama([_call("ops_memory"), _call("ops_memory"), {"content": " "}])
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: "ok")
    a.run("q")
    assert a.last_outcome == "empty"


def test_declined_call_is_not_a_repeat(ollama):
    o = ollama([_call("write_file", path="/x", content="a"), _call("ops_memory"), {"content": "done"}])
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: "ok", confirm=lambda n, args: False,
                  write_tools={"write_file"},
                  tool_schemas=[{"type": "function", "function": {"name": "ops_memory"}}])
    assert a.run("q") == "done"
    assert all(r["tools"] for r in o.requests)                         # tools never dropped
