"""scripts/eval_tools.py: the shipped eval sets stay valid against the kits, scoring
rules, and a full run against a stub /api/chat (no tool is ever executed)."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import eval_tools as ev  # noqa: E402

KITS = ["ops", "netdiag", "forge", "server", "resources"]     # every kit with an eval set of its own


@pytest.fixture(scope="module")
def menu():
    return ev.kit_schemas(KITS) + ev.core_schemas()


def test_every_kit_with_an_eval_set_validates(menu):
    assert ev.available_kits() == ["forge", "hard", "netdiag", "ops", "resources", "server"]
    for kit in KITS:
        cases = ev.load_evals(os.path.join(ev.EVAL_DIR, f"{kit}.jsonl"), menu)
        assert len(cases) >= 15
        assert all(c["tool"].startswith(kit + "_") for c in cases)
        assert ev.set_kits(os.path.join(ev.EVAL_DIR, f"{kit}.jsonl")) == [kit]


def test_every_verified_kit_command_has_at_least_one_case(menu):
    for kit in KITS:
        cases = ev.load_evals(os.path.join(ev.EVAL_DIR, f"{kit}.jsonl"), menu)
        covered = {c["tool"] for c in cases}
        for s in ev.kit_schemas([kit]):
            assert s["function"]["name"] in covered, s["function"]["name"]


def test_eval_sets_carry_no_deployment_identity():
    text = "".join(open(os.path.join(ev.EVAL_DIR, f)).read().lower() for f in os.listdir(ev.EVAL_DIR))
    for word in ("tokyo7", "hihilabs", "hihi", "camagent", "plex", "andrew", "loyd."):
        assert word not in text, word


@pytest.mark.parametrize("line,msg", [
    ("{not json", "not JSON"),
    ('{"id": "a", "task": "t"}', "'tool' is required"),
    ('{"id": "a", "task": "t", "tool": "ops_nope"}', "unknown tool ops_nope"),
    ('{"id": "a", "task": "t", "tool": "ops_memory", "accept": ["nope"]}', "unknown tool nope"),
    ('{"id": "a", "task": "t", "tool": "ops_disk_usage", "args": {"dir": "/"}}', "no parameter 'dir'"),
    ('{"id": "a", "task": "t", "tool": "ops_memory"}\n{"id": "a", "task": "u", "tool": "ops_memory"}', "duplicate id a"),
])
def test_load_evals_rejects_bad_lines(tmp_path, menu, line, msg):
    p = tmp_path / "x.jsonl"
    p.write_text(line + "\n")
    with pytest.raises(ev.EvalError, match=msg):
        ev.load_evals(str(p), menu)


def test_score():
    c = {"tool": "netdiag_ping", "args": {"host": "Example.com", "count": 5}, "accept": ["netdiag_triage"]}
    assert ev.score(c, "netdiag_ping", {"host": "example.com", "count": "5", "extra": 1}) == (True, True)
    assert ev.score(c, "netdiag_ping", {"host": " example.com "}) == (True, False)       # missing count
    assert ev.score(c, "netdiag_ping", {"host": "example.org", "count": 5}) == (True, False)
    assert ev.score(c, "netdiag_triage", {}) == (True, False)                            # accepted: tool only
    assert ev.score(c, "run_shell", {"command": "ping example.com"}) == (False, False)
    assert ev.score(c, None, None) == (False, False)
    assert ev.score({"tool": "ops_memory"}, "ops_memory", None) == (True, True)          # no must-have args


def test_menu_cut_keeps_the_expected_tool(menu):
    c = {"tool": menu[-1]["function"]["name"]}
    cut = ev.menu_for(c, menu, 5)
    assert len(cut) == 5 and cut[0]["function"]["name"] == c["tool"]
    assert ev.menu_for(c, menu, 0) is menu and ev.menu_for(c, menu, 999) is menu


class StubOllama:
    """Answers /api/chat from a function of the request; records every request."""

    def __init__(self, answer):
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                msg = answer(body)
                if msg is None:
                    self.send_response(500)
                    self.end_headers()
                    return
                out = json.dumps({"message": {"role": "assistant", **msg}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def stub():
    made = []

    def make(answer):
        made.append(StubOllama(answer))
        return made[-1]
    yield make
    for s in made:
        s.close()


@pytest.fixture
def small(tmp_path):
    """A 4-case eval set for the real ops kit."""
    d = tmp_path / "evals"
    d.mkdir()
    (d / "ops.jsonl").write_text("\n".join(json.dumps(c) for c in [
        {"id": "1", "task": "ram?", "tool": "ops_memory"},
        {"id": "2", "task": "disk on /data?", "tool": "ops_disk_usage", "args": {"path": "/data"}},
        {"id": "3", "task": "logs of web", "tool": "ops_container_logs", "args": {"name": "web"}},
        {"id": "4", "task": "gpus?", "tool": "ops_gpu_status"},
    ]) + "\n")
    return str(d)


def _native(tool, /, **args):
    return {"content": "", "tool_calls": [{"function": {"name": tool, "arguments": args}}]}


def test_run_scores_right_wrong_args_text_json_and_no_call(stub, small):
    replies = {"ram?": _native("ops_memory"),
               "disk on /data?": _native("ops_disk_usage", path="/"),                    # right tool, wrong arg
               "logs of web": {"content": '{"name": "ops_container_logs", "arguments": {"name": "web"}}'},
               "gpus?": {"content": "I think the GPUs are fine."}}                       # no call at all
    s = stub(lambda body: replies[body["messages"][-1]["content"]])
    r = ev.run("stub-model", s.url, ["ops"], core=False, eval_dir=small)
    k = r["kits"]["ops"]
    assert (k["n"], k["tool_ok"], k["args_ok"]) == (4, 3, 2)
    assert (k["tool_acc"], k["args_acc"]) == (0.75, 0.5)
    assert r["total"]["n"] == 4 and "cases" not in r["total"]
    assert len(s.requests) == 4                                                          # one question per case
    names = [t["function"]["name"] for t in s.requests[0]["tools"]]
    assert names and all(n.startswith("ops_") for n in names)                            # --no-core menu
    assert s.requests[0]["options"]["temperature"] == 0
    text = ev.render(r)
    assert "ops        tool 3/4 (75%)   tool+args 2/4 (50%)" in text
    assert "✗ 2 wrong args: wanted ops_disk_usage" in text
    assert "✗ 4 wrong tool: wanted ops_gpu_status, got no tool call" in text
    assert "✗ 1" not in text and "✗ 3" not in text


def test_core_tools_are_in_the_menu_by_default_and_max_tools_cuts_it(stub, small):
    s = stub(lambda body: _native("run_shell", command="free -m"))
    r = ev.run("m", s.url, ["ops"], eval_dir=small)
    names = [t["function"]["name"] for t in s.requests[0]["tools"]]
    assert "run_shell" in names and "ops_memory" in names
    assert r["kits"]["ops"]["tool_ok"] == 0                                              # the tempting wrong answer
    s2 = stub(lambda body: _native("ops_memory"))
    ev.run("m", s2.url, ["ops"], eval_dir=small, max_tools=3)
    for req, want in zip(s2.requests, ["ops_memory", "ops_disk_usage", "ops_container_logs", "ops_gpu_status"]):
        menu = [t["function"]["name"] for t in req["tools"]]
        assert len(menu) == 3 and want in menu


def test_a_failed_call_is_a_miss_not_a_crash(stub, small):
    s = stub(lambda body: None)                                                          # HTTP 500 every time
    r = ev.run("m", s.url, ["ops"], core=False, eval_dir=small, timeout=5)
    assert r["kits"]["ops"]["tool_ok"] == 0 and r["total"]["errors"] == 4
    assert "4 call(s) failed" in ev.render(r)


def test_main_prints_a_report_and_json(stub, capsys):
    s = stub(lambda body: _native("ops_memory"))
    assert ev.main(["--model", "m", "--url", s.url, "--kits", "ops", "--no-core"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("model m ·") and "total" in out
    assert ev.main(["--model", "m", "--url", s.url, "--kits", "ops", "--no-core", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["kits"]["ops"]["n"] >= 15


def test_main_reports_a_missing_eval_set(capsys):
    assert ev.main(["--model", "m", "--url", "http://127.0.0.1:9", "--kits", "hihilabs"]) == 2
    assert "eval_tools:" in capsys.readouterr().err


def test_main_says_so_when_the_model_server_is_unreachable(capsys):
    assert ev.main(["--model", "m", "--url", "http://127.0.0.1:9", "--kits", "ops", "--timeout", "2"]) == 3
    cap = capsys.readouterr()
    assert "no answer from m at http://127.0.0.1:9" in cap.err and cap.out == ""


def test_render_names_an_accepted_alternative(stub, tmp_path):
    d = tmp_path / "evals"
    d.mkdir()
    (d / "ops.jsonl").write_text(json.dumps({"id": "a", "task": "image of web?", "tool": "ops_containers",
                                             "accept": ["get_container_status"]}) + "\n")
    s = stub(lambda body: {"content": "", "tool_calls": [{"function": {"name": "get_container_status", "arguments": {"name": "web"}}}]})
    r = ev.run("m", s.url, ["ops"], eval_dir=str(d))
    assert (r["kits"]["ops"]["tool_ok"], r["kits"]["ops"]["args_ok"]) == (1, 0)
    text = ev.render(r)
    assert "~ a accepted alternative: get_container_status (wanted ops_containers)" in text and "✗" not in text


def test_a_trimmed_menu_drops_alternatives_it_does_not_have(stub, tmp_path, menu):
    d = tmp_path / "evals"
    d.mkdir()
    line = {"id": "a", "task": "image of web?", "tool": "ops_containers", "accept": ["get_container_status"]}
    (d / "ops.jsonl").write_text(json.dumps(line) + "\n")
    kit_only = ev.kit_schemas(["ops"])                                   # a menu without get_container_status
    with pytest.raises(ev.EvalError, match="unknown tool get_container_status"):
        ev.load_evals(str(d / "ops.jsonl"), kit_only)                    # the strict repo check still catches typos
    assert ev.load_evals(str(d / "ops.jsonl"), kit_only, strict_accept=False)[0]["accept"] == []
    with pytest.raises(ev.EvalError, match="unknown tool ops_nope"):     # the expected tool is never optional
        (d / "x.jsonl").write_text(json.dumps({"id": "b", "task": "t", "tool": "ops_nope"}) + "\n")
        ev.load_evals(str(d / "x.jsonl"), kit_only, strict_accept=False)


def test_the_pocket_profile_menu_can_be_scored(stub, monkeypatch):
    """What failed on Tokyo7: evals/ops.jsonl accepts a core tool the pocket menu doesn't show."""
    full = ev.core_schemas()
    monkeypatch.setattr(ev, "core_schemas", lambda: [s for s in full
                                                     if s["function"]["name"] in ("search_kb", "read_kb", "read_file")])
    s = stub(lambda body: _native("ops_memory"))
    r = ev.run("m", s.url, ["ops", "netdiag"])
    assert r["tools_in_menu"] == 19 and r["total"]["n"] == 34


# ---- the hard set: no-tool, ambiguous and multi-step cases ----

def test_hard_set_validates_and_has_every_kind(menu):
    path = os.path.join(ev.EVAL_DIR, "hard.jsonl")
    assert ev.set_kits(path) == ["ops", "netdiag"]
    cases = ev.load_evals(path, menu)
    kinds = ["steps" if "steps" in c else ("none" if c["tool"] is None else "call") for c in cases]
    assert kinds.count("none") >= 5 and kinds.count("steps") >= 5 and kinds.count("call") >= 5
    assert any(len(c["steps"]) > 1 for c in cases if "steps" in c)


def test_score_no_tool_and_answer_ok():
    assert ev.score({"tool": None}, None, None) == (True, True)
    assert ev.score({"tool": None}, "ops_memory", {}) == (False, False)
    assert ev.answer_ok({}, "anything") is None
    c = {"answer_has": ["Worker", ["closed", "refused"]]}
    assert ev.answer_ok(c, "the WORKER port is Closed") is True
    assert ev.answer_ok(c, "the worker is fine") is False
    assert ev.answer_ok(c, None) is False


@pytest.mark.parametrize("line,msg", [
    ({"id": "a", "task": "t", "steps": []}, "'steps' must be a non-empty list"),
    ({"id": "a", "task": "t", "steps": [{"tool": "ops_memory"}]}, "step 1 needs a 'tool' and a canned 'result'"),
    ({"id": "a", "task": "t", "steps": [{"tool": "ops_nope", "result": "x"}]}, "step 1: unknown tool ops_nope"),
    ({"id": "a", "task": "t", "steps": [{"tool": "ops_disk_usage", "args": {"dir": "/"}, "result": "x"}]},
     "no parameter 'dir'"),
    ({"id": "a", "task": "t", "tool": "ops_memory", "answer_has": ["x"]}, "needs a no-tool or multi-step case"),
    ({"id": "a", "task": "t", "tool": None, "answer_has": "x"}, "'answer_has' must be a list"),
])
def test_load_evals_rejects_bad_hard_lines(tmp_path, menu, line, msg):
    p = tmp_path / "x.jsonl"
    p.write_text(json.dumps(line) + "\n")
    with pytest.raises(ev.EvalError, match=msg):
        ev.load_evals(str(p), menu)


@pytest.fixture
def hardset(tmp_path):
    d = tmp_path / "evals"
    d.mkdir()
    (d / "mix.jsonl").write_text("\n".join(json.dumps(c) for c in [
        {"meta": {"kits": ["ops"]}},
        {"id": "none", "task": "what is RAM?", "tool": None, "answer_has": ["memory"]},
        {"id": "steps", "task": "which container restarts and why?", "answer_has": ["worker", "redis"], "steps": [
            {"tool": "ops_containers", "result": "worker Restarting"},
            {"tool": "ops_container_logs", "args": {"name": "worker"}, "result": "cannot reach redis"}]},
    ]) + "\n")
    return str(d)


def _script(replies):
    """A stub that answers each case from a per-task list of replies, in order."""
    left = {task: list(r) for task, r in replies.items()}
    return lambda body: left[body["messages"][1]["content"]].pop(0)


def test_multi_step_and_no_tool_cases_scored_right(stub, hardset):
    s = stub(_script({
        "what is RAM?": [{"content": "RAM is the machine's working memory."}],
        "which container restarts and why?": [
            _native("ops_containers"), _native("ops_container_logs", name="worker", lines=50),
            {"content": "The worker container restarts because it cannot reach Redis."}]}))
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset)
    k = r["kits"]["mix"]
    assert (k["n"], k["tool_ok"], k["args_ok"], k["answer_n"], k["answer_ok"]) == (2, 2, 2, 2, 2)
    assert "answer 2/2" in ev.render(r) and "✗" not in ev.render(r)
    steps = [q for q in s.requests if q["messages"][1]["content"].startswith("which")]
    assert len(steps) == 3                                               # two calls, then the answer
    assert steps[1]["messages"][-1] == {"role": "tool", "name": "ops_containers", "content": "worker Restarting"}
    assert steps[2]["messages"][-1]["content"] == "cannot reach redis"   # canned result fed back, nothing run


def test_multi_step_failures_are_explained(stub, hardset):
    s = stub(_script({
        "what is RAM?": [_native("ops_memory")],                                  # called a tool for a chat question
        "which container restarts and why?": [_native("ops_containers"), _native("ops_memory")]}))  # wrong 2nd step
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset)
    k = r["kits"]["mix"]
    assert (k["tool_ok"], k["answer_ok"]) == (0, 0)
    text = ev.render(r)
    assert "✗ none wrong tool: wanted (no tool), got ops_memory({})" in text
    assert "✗ steps wrong tool at step 2: wanted ops_containers -> ops_container_logs, got ops_memory({})" in text


def test_calling_another_tool_instead_of_answering_fails_the_answer(stub, hardset):
    s = stub(_script({
        "what is RAM?": [{"content": "It is memory."}],
        "which container restarts and why?": [
            _native("ops_containers"), _native("ops_container_logs", name="worker"), _native("ops_memory")]}))
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset)
    k = r["kits"]["mix"]
    assert (k["tool_ok"], k["args_ok"], k["answer_ok"]) == (2, 2, 1)
    assert "✗ steps called ops_memory instead of answering" in ev.render(r)


def test_text_json_calls_get_their_result_as_an_observation(stub, hardset):
    s = stub(_script({
        "what is RAM?": [{"content": "memory"}],
        "which container restarts and why?": [
            {"content": '{"name": "ops_containers", "arguments": {}}'},
            {"content": '{"name": "ops_container_logs", "arguments": {"name": "worker"}}'},
            {"content": "worker cannot reach redis"}]}))
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset)
    assert r["kits"]["mix"]["answer_ok"] == 2
    obs = [q for q in s.requests if q["messages"][1]["content"].startswith("which")][1]["messages"][-1]
    assert obs["role"] == "user" and obs["content"].startswith("Observation from ops_containers:")


def test_max_tools_keeps_every_step_tool(menu):
    case = {"steps": [{"tool": "netdiag_port"}, {"tool": "netdiag_ping"}]}
    names = [s["function"]["name"] for s in ev.menu_for(case, menu, 4)]
    assert len(names) == 4 and "netdiag_port" in names and "netdiag_ping" in names


def test_a_set_with_meta_loads_its_kits_and_a_missing_set_is_an_error(stub, hardset):
    s = stub(lambda body: {"content": "memory"})
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset)
    assert r["tools_in_menu"] == len(ev.kit_schemas(["ops"]))            # the meta line picked the kit
    with pytest.raises(ev.EvalError, match="no eval set nope"):
        ev.run("m", s.url, ["nope"], eval_dir=hardset)


# ---- --loop: the same cases through Loyd's real agent loop ----

def _seq(replies):
    """A stub that answers each case's requests in order, whatever the messages look like."""
    left = {task: list(r) for task, r in replies.items()}
    return lambda body: left[body["messages"][1]["content"]].pop(0)


def test_loop_mode_forgives_an_extra_call_and_uses_the_repeat_guard(stub, hardset):
    s = stub(_seq({
        "what is RAM?": [{"content": "RAM is working memory."}],
        "which container restarts and why?": [
            _native("ops_containers"),
            _native("ops_memory"),                                       # a detour: not fatal in loop mode
            _native("ops_container_logs", name="worker"),
            _native("ops_container_logs", name="worker"),                # a repeat: the guard takes the tools away
            {"content": "The worker restarts because it cannot reach Redis."}]}))
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset, loop=True)
    k = r["kits"]["mix"]
    assert r["mode"] == "loop"
    assert (k["tool_ok"], k["args_ok"], k["answer_ok"], k["extra_calls"]) == (2, 2, 2, 1)
    row = [c for c in k["cases"] if c["id"] == "steps"][0]
    assert row["calls"] == ["ops_containers", "ops_memory", "ops_container_logs"]   # the repeat was served from cache
    assert row["outcome"] == "final"
    last = [q for q in s.requests if q["messages"][1]["content"].startswith("which")][-1]
    assert last["tools"] == []                                           # the real repeat guard fired
    text = ev.render(r)
    assert "through Loyd's real loop" in text and "1 extra call(s)" in text and "✗" not in text
    strict = ev.run("m", stub(_seq({
        "what is RAM?": [{"content": "RAM is working memory."}],
        "which container restarts and why?": [_native("ops_containers"), _native("ops_memory")]})).url,
        ["mix"], core=False, eval_dir=hardset)
    assert strict["kits"]["mix"]["tool_ok"] == 1                         # the same detour fails the strict run


def test_loop_mode_still_fails_what_really_failed(stub, hardset):
    s = stub(_seq({
        "what is RAM?": [_native("ops_memory"), {"content": "You have 64 GB of memory."}],   # a tool for a chat question
        "which container restarts and why?": [
            _native("ops_containers"), {"content": "One of them is restarting."}]}))         # gave up after step 1
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset, loop=True)
    k = r["kits"]["mix"]
    assert (k["tool_ok"], k["answer_ok"]) == (0, 0)
    text = ev.render(r)
    assert "✗ none wrong tool: wanted (no tool), got ops_memory" in text
    assert ("✗ steps stopped after step 1: answered without calling ops_container_logs "
            "(wanted ops_containers -> ops_container_logs)") in text           # not blamed on the last tool it did call


def test_loop_mode_step_limit_is_not_an_answer(stub, hardset):
    calls = [_native("ops_containers"), _native("ops_container_logs", name="worker")]
    wander = [_native("ops_disk_usage", path=f"/{i}") for i in range(5)]
    s = stub(_seq({
        "what is RAM?": [{"content": "memory"}],
        "which container restarts and why?": calls + wander + [{"content": "worker cannot reach redis"}]}))
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset, loop=True)
    row = [c for c in r["kits"]["mix"]["cases"] if c["id"] == "steps"][0]
    assert row["tool_ok"] and row["outcome"] == "step_limit" and row["answer_ok"] is False
    assert row["extra_calls"] == 5
    assert "✗ steps ended as step_limit without a usable answer" in ev.render(r)


def test_loop_mode_reports_wrong_args_and_dead_servers(stub, hardset):
    s = stub(_seq({
        "what is RAM?": [{"content": "memory"}],
        "which container restarts and why?": [
            _native("ops_containers"), _native("ops_container_logs", name="web"),
            {"content": "worker cannot reach redis"}]}))
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset, loop=True)
    k = r["kits"]["mix"]
    assert (k["tool_ok"], k["args_ok"]) == (2, 1)
    assert '✗ steps wrong args' in ev.render(r) and '"name": "web"' in ev.render(r)
    dead = ev.run("m", "http://127.0.0.1:9", ["mix"], core=False, eval_dir=hardset, loop=True, timeout=2)
    assert dead["total"]["errors"] == 2 and dead["total"]["tool_ok"] == 0


def test_main_loop_flag(stub, capsys):
    s = stub(lambda body: {"content": "memory"})
    assert ev.main(["--model", "m", "--url", s.url, "--sets", "ops", "--no-core", "--loop"]) == 0
    assert "through Loyd's real loop" in capsys.readouterr().out


# ---- an OpenAI-style model server (llama.cpp, Basalt): both modes ----

class StubOpenAI:
    """Answers /v1/chat/completions from a per-task script; records every request."""

    def __init__(self, replies):
        self.requests, left = [], {t: list(r) for t, r in replies.items()}
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path, body))
                msg = left[body["messages"][1]["content"]].pop(0)
                out = json.dumps({"choices": [{"message": {"role": "assistant", **msg}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def _oa_call(tool, /, **args):
    return {"content": None, "tool_calls": [{"id": "c1", "type": "function",
                                             "function": {"name": tool, "arguments": json.dumps(args)}}]}


@pytest.mark.parametrize("loop", [False, True])
def test_openai_style_server_works_in_both_modes(hardset, monkeypatch, loop):
    monkeypatch.setenv("LOYD_LLM_API", "openai")
    s = StubOpenAI({
        "what is RAM?": [{"content": "RAM is working memory."}],
        "which container restarts and why?": [
            _oa_call("ops_containers"), _oa_call("ops_container_logs", name="worker"),
            {"content": "The worker restarts: it cannot reach Redis."}]})
    try:
        r = ev.run("qwen4", s.url, ["mix"], core=False, eval_dir=hardset, loop=loop)
    finally:
        s.close()
    k = r["kits"]["mix"]
    assert (k["tool_ok"], k["args_ok"], k["answer_ok"], k["errors"]) == (2, 2, 2, 0)
    assert all(path == "/v1/chat/completions" for path, _ in s.requests)
    last = [b for _, b in s.requests if b["messages"][1]["content"].startswith("which")][-1]["messages"]
    assert last[-1]["role"] == "tool" and last[-1]["tool_call_id"] and last[-1]["content"] == "cannot reach redis"
    assert isinstance(last[-2]["tool_calls"][0]["function"]["arguments"], str)      # OpenAI wants a string


def test_loop_mode_one_call_case_stops_at_its_first_call(stub, tmp_path):
    d = tmp_path / "evals"
    d.mkdir()
    (d / "ops.jsonl").write_text("\n".join(json.dumps(c) for c in [
        {"id": "right", "task": "ram?", "tool": "ops_memory"},
        {"id": "alt", "task": "image of web?", "tool": "ops_containers", "accept": ["ops_container_logs"]},
        {"id": "wrong", "task": "gpus?", "tool": "ops_gpu_status"},
        {"id": "args", "task": "disk on /data?", "tool": "ops_disk_usage", "args": {"path": "/data"}},
    ]) + "\n")
    s = stub(_seq({"ram?": [_native("ops_memory")],
                   "image of web?": [_native("ops_container_logs", name="web")],
                   "gpus?": [_native("ops_memory")],
                   "disk on /data?": [_native("ops_disk_usage", path="/")]}))
    r = ev.run("m", s.url, ["ops"], core=False, eval_dir=str(d), loop=True)
    k = r["kits"]["ops"]
    assert len(s.requests) == 4                                          # one request each: nothing after the call
    assert (k["tool_ok"], k["args_ok"], k["extra_calls"]) == (3, 1, 0)
    text = ev.render(r)
    assert "~ alt accepted alternative: ops_container_logs" in text
    assert "✗ wrong wrong tool: wanted ops_gpu_status, got ops_memory({})" in text
    assert '✗ args wrong args: wanted ops_disk_usage, got ops_disk_usage({"path": "/"})' in text


def test_loop_mode_answers_a_call_missing_arguments_the_way_loyd_does(stub, hardset):
    s = stub(_seq({
        "what is RAM?": [{"content": "memory"}],
        "which container restarts and why?": [
            _native("ops_containers"),
            _native("ops_container_logs"),                               # no name: refused, nothing "run"
            _native("ops_container_logs", name="worker"),
            {"content": "worker cannot reach redis"}]}))
    r = ev.run("m", s.url, ["mix"], core=False, eval_dir=hardset, loop=True)
    k = r["kits"]["mix"]
    assert (k["tool_ok"], k["args_ok"], k["answer_ok"], k["bad_calls"], k["extra_calls"]) == (2, 2, 2, 1, 0)
    third = [q for q in s.requests if q["messages"][1]["content"].startswith("which")][2]["messages"][-1]
    assert third["content"].startswith("ERROR: ops_container_logs was called without a required argument: name")
    assert "1 call(s) missing arguments" in ev.render(r)
