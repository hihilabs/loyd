"""loyd_core parsing and the confirm path. The conclude-guard on the last step is in
test_brain.py (test_outcome_step_limit); the repeat guard is in test_repeat_guard.py."""
import pytest

from loyd_core import LoydAgent, _extract_call, _first_json_obj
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


@pytest.mark.parametrize("text,want", [
    ("no json here", None),
    ("", None),
    ('{"a": 1}', '{"a": 1}'),
    ('sure: {"a": {"b": 2}} done', '{"a": {"b": 2}}'),
    ('{"a": 1} {"b": 2}', '{"a": 1}'),                       # first object only, not merged
    ('{"cmd": "echo }{"}', '{"cmd": "echo }{"}'),            # braces inside a string
    (r'{"s": "quote \" and }"} tail', r'{"s": "quote \" and }"}'),   # escaped quote
    ('{"a": 1', None),                                       # never closed
])
def test_first_json_obj(text, want):
    assert _first_json_obj(text) == want


def test_extract_call_native():
    msg = {"content": "", "tool_calls": [{"function": {"name": "ops_memory", "arguments": {"x": 1}}},
                                         {"function": {"name": "second", "arguments": {}}}]}
    assert _extract_call(msg) == ("ops_memory", {"x": 1}, "native")       # first call wins


def test_extract_call_native_string_and_bad_arguments():
    call = lambda a: {"tool_calls": [{"function": {"name": "t", "arguments": a}}]}   # noqa: E731
    assert _extract_call(call('{"path": "/x"}')) == ("t", {"path": "/x"}, "native")
    assert _extract_call(call("not json")) == ("t", {}, "native")
    assert _extract_call(call(None)) == ("t", {}, "native")


def test_extract_call_text_json_shapes():
    assert _extract_call({"content": 'I will check. {"name": "read_file", "arguments": {"path": "/a"}}'}) == \
        ("read_file", {"path": "/a"}, "text-json")
    assert _extract_call({"content": '{"function": {"name": "run_shell", "arguments": {"command": "ls"}}}'}) == \
        ("run_shell", {"command": "ls"}, "text-json")
    assert _extract_call({"content": '{"name": "ops_memory"}'}) == ("ops_memory", {}, "text-json")
    assert _extract_call({"content": '{"name": "t", "arguments": "oops"}'}) == ("t", {}, "text-json")


def test_extract_call_none():
    for content in ("just an answer", '{"answer": 42}', "{broken", "", None):
        assert _extract_call({"content": content}) == (None, None, "none")
    assert _extract_call({}) == (None, None, "none")


def test_native_prefers_tool_calls_over_json_in_content():
    msg = {"content": '{"name": "from_text"}', "tool_calls": [{"function": {"name": "from_native", "arguments": {}}}]}
    assert _extract_call(msg)[0] == "from_native"


def _call(name, **args):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def test_confirmed_write_runs(ollama):
    o = ollama([_call("write_file", path="/x", content="hi"), {"content": "written"}])
    asked, ran = [], []
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: ran.append((n, args)) or "Created /x",
                  confirm=lambda n, args: asked.append(n) or True, write_tools={"write_file"})
    assert a.run("write it") == "written"
    assert asked == ["write_file"] and ran == [("write_file", {"path": "/x", "content": "hi"})]


def test_declined_write_never_runs_and_the_model_is_told(ollama):
    o = ollama([_call("write_file", path="/x", content="hi"), {"content": "ok, left it"}])
    ran, events = [], []
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: ran.append(n) or "x",
                  confirm=lambda n, args: False, write_tools={"write_file"},
                  on_event=lambda kind, data: events.append(kind))
    assert a.run("write it") == "ok, left it"
    assert ran == [] and "tool_declined" in events and "tool_result" not in events
    assert "DECLINED" in o.requests[-1]["messages"][-1]["content"]
    assert a.last_outcome == "final"


def test_read_tools_are_not_confirmed(ollama):
    o = ollama([_call("ops_memory"), {"content": "fine"}])
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: "ok", write_tools={"write_file"},
                  confirm=lambda n, args: pytest.fail("asked to confirm a read tool"))
    assert a.run("q") == "fine"


def test_text_json_call_gets_its_observation_as_a_user_turn(ollama):
    o = ollama([{"content": '{"name": "ops_memory", "arguments": {}}'}, {"content": "64 GB"}])
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: "MemFree 64G")
    assert a.run("q") == "64 GB"
    last = o.requests[-1]["messages"][-1]
    assert last["role"] == "user" and "Observation from ops_memory" in last["content"]


def test_no_executor(ollama):
    o = ollama([_call("ops_memory")])
    a = LoydAgent(ollama_url=o.url)
    assert "no tool executor" in a.run("q") and a.last_outcome == "no_executor"


def test_a_huge_answer_is_cut_to_fit_the_window(ollama):
    o = ollama([{"content": '{"name": "read_file", "arguments": {"path": "/big"}}'}, {"content": "done"}])
    seen = []
    a = LoydAgent(ollama_url=o.url, execute=lambda n, args: "x" * 100000, num_ctx=16384,
                  on_event=lambda kind, data: seen.append((kind, data)))
    assert a.run("q") == "done"
    shown = o.requests[-1]["messages"][-1]["content"]
    assert len(shown) < 17000 and "more characters cut so this fits" in shown
    assert [len(d["result"]) for k, d in seen if k == "tool_result"] == [100000]   # the person sees it all
