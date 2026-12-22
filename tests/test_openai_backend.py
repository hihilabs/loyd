"""loyd_core speaking to an OpenAI-style model server (llama.cpp, Basalt, vLLM, LM Studio)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from loyd_core import LoydAgent


class FakeOpenAI:
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path, body))
                data = json.dumps({"choices": [{"message": outer.replies.pop(0)}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


SCHEMA = [{"type": "function", "function": {"name": "memory", "description": "RAM",
                                             "parameters": {"type": "object", "properties": {}}}}]


def test_tool_call_round_trip_keeps_the_call_id_and_string_arguments(monkeypatch):
    monkeypatch.delenv("LOYD_LLM_THINK", raising=False)
    srv = FakeOpenAI([
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "call_7", "type": "function", "function": {"name": "memory", "arguments": "{}"}}]},
        {"role": "assistant", "content": "8 GB free"},
    ])
    try:
        ran = []
        a = LoydAgent(model="m", ollama_url=srv.url + "/v1", api="openai", think="off",
                      tool_schemas=SCHEMA, execute=lambda n, args: ran.append(n) or "Mem: 8G free")
        assert a.run("how much ram?") == "8 GB free" and ran == ["memory"] and a.last_outcome == "final"
        path, second = srv.requests[1]
        assert path == "/v1/chat/completions"                    # a trailing /v1 is not doubled
        tool_msg = second["messages"][-1]
        assert tool_msg == {"role": "tool", "tool_call_id": "call_7", "content": "Mem: 8G free"}
        assert isinstance(second["messages"][-2]["tool_calls"][0]["function"]["arguments"], str)
        assert second["chat_template_kwargs"] == {"enable_thinking": False}
    finally:
        srv.close()


def test_unknown_api_is_refused():
    with pytest.raises(ValueError):
        LoydAgent(api="grpc")


def test_ollama_think_flag_is_sent_only_when_set(monkeypatch):
    monkeypatch.setenv("LOYD_LLM_THINK", "off")
    assert LoydAgent().think is False
    monkeypatch.setenv("LOYD_LLM_THINK", "")
    assert LoydAgent().think is None
