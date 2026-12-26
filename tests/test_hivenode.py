"""hivenode.py: a standalone Loyd checks in with Hi Hi and answers ai_task jobs over the
same worker protocol Hi Hi's GPU workers use."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import hivenode
from test_brain import FakeOllama


class FakeHiHi:
    def __init__(self, jobs, claim_status=200):
        self.jobs, self.calls, self.claim_status = list(jobs), [], claim_status
        outer = self

        class H(BaseHTTPRequestHandler):
            def _send(self, code, obj):
                out = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def do_GET(self):
                outer.calls.append(("GET", self.path, None, self.headers.get("X-Worker-Key")))
                self._send(200, {"jobs": outer.jobs})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                outer.calls.append(("POST", self.path, body, self.headers.get("X-Worker-Key")))
                if self.path.endswith("/claim/"):
                    return self._send(outer.claim_status, {})
                if self.path == "/workers/api/heartbeat/":
                    return self._send(200, {"ok": True, "role_model": "", "poll_interval": 5})
                self._send(200, {"ok": True})

            def log_message(self, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/workers"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def posted(self, suffix):
        return [c[2] for c in self.calls if c[0] == "POST" and c[1].endswith(suffix)]


def _hive(hihi, model, **extra):
    env = {"LOYD_HIVE_URL": hihi.url, "LOYD_HIVE_NAME": "binsky-box-loyd", "LOYD_HIVE_KEY": "k" * 64,
           "OLLAMA_URL": model.url, "OLLAMA_AI_MODEL": "qwen3.5:4b", "LOYD_HIVE_GPU": "RTX 4060 Ti", **extra}
    return hivenode.from_env(env)


def test_off_unless_all_three_are_set():
    assert hivenode.from_env({"LOYD_HIVE_URL": "https://x/workers"}) is None


def test_refuses_plain_http_to_a_remote_hub():
    with pytest.raises(SystemExit):
        hivenode.from_env({"LOYD_HIVE_URL": "http://hihilabs.xyz/workers", "LOYD_HIVE_NAME": "n",
                           "LOYD_HIVE_KEY": "k"})


def test_heartbeat_names_the_node_and_what_it_can_do():
    hihi, model = FakeHiHi([]), FakeOllama([])
    try:
        h = _hive(hihi, model)
        assert h.heartbeat() and h.poll == 5
        _, path, body, key = hihi.calls[0]
        assert path == "/workers/api/heartbeat/" and key == "k" * 64
        assert body["name"] == "binsky-box-loyd" and body["worker_type"] == "pull"
        assert {"ai_task", "gpu", "model:qwen3.5:4b"} <= set(body["capabilities"])
    finally:
        hihi.close(); model.close()


def test_chat_round_hands_back_one_assistant_message_in_ollama_shape():
    job = {"id": 7, "type": "ai_task", "payload": {"messages": [{"role": "user", "content": "disk?"}],
                                                    "tools": [{"type": "function", "function": {"name": "df"}}]}}
    hihi = FakeHiHi([job])
    model = FakeOllama([{"content": "", "tool_calls": [{"function": {"name": "df", "arguments": "{\"p\": \"/\"}"}}]}])
    try:
        h = _hive(hihi, model)
        assert h.tick()
        done = hihi.posted("/7/complete/")[0]
        assert done["message"]["tool_calls"] == [{"function": {"name": "df", "arguments": {"p": "/"}}}]
        assert done["backend"] == "local" and "elapsed_s" in done
        assert model.requests[0]["tools"][0]["function"]["name"] == "df"
        assert any(c[1] == "/workers/api/jobs/pending/?worker=binsky-box-loyd&type=ai_task" for c in hihi.calls)
    finally:
        hihi.close(); model.close()


def test_one_shot_uses_loyds_own_tools_read_only():
    job = {"id": 8, "type": "ai_task", "payload": {"prompt": "which projects do you know?"}}
    hihi = FakeHiHi([job])
    model = FakeOllama([{"content": "", "tool_calls": [{"function": {"name": "search_kb", "arguments": {"query": "map"}}}]},
                        {"content": "Loyd's own docs cover it."}])
    try:
        h = _hive(hihi, model)
        assert h.tick()
        assert hihi.posted("/8/complete/")[0]["text"] == "Loyd's own docs cover it."
    finally:
        hihi.close(); model.close()


def test_a_job_taken_by_another_node_is_left_alone():
    hihi, model = FakeHiHi([{"id": 9, "type": "ai_task", "payload": {"prompt": "x"}}], claim_status=409), FakeOllama([])
    try:
        assert _hive(hihi, model).tick() is False and not hihi.posted("/complete/")
    finally:
        hihi.close(); model.close()


def test_a_failed_job_is_reported_as_an_error():
    hihi, model = FakeHiHi([{"id": 10, "type": "ai_task", "payload": {}}]), FakeOllama([])
    try:
        h = _hive(hihi, model)
        assert h.tick()
        assert "no prompt or messages" in hihi.posted("/10/error/")[0]["error"]
        assert h.busy == 0 and h.failed == 1
    finally:
        hihi.close(); model.close()
