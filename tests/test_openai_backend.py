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


def test_a_streamed_reply_is_put_back_together(monkeypatch):
    """`data:` events: a tool call in pieces, then words as they come."""
    monkeypatch.delenv("LOYD_LLM_THINK", raising=False)
    call = [{"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "memory", "arguments": ""}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": "{\"a\""}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": ": 1}"}}]}]
    turns, sent = [call, [{"content": "8 GB"}, {"content": " free"}]], []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            for d in turns.pop(0):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": d}]}).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ran, said = [], []
    a = LoydAgent(model="m", ollama_url=f"http://127.0.0.1:{srv.server_port}", api="openai", stream=True, tool_schemas=SCHEMA,
                  execute=lambda n, args: ran.append((n, args)) or "Mem: 8G free",
                  on_event=lambda k, d: said.append(d["text"]) if k == "delta" else None)
    assert a.run("how much ram?") == "8 GB free"
    srv.shutdown()
    assert ran == [("memory", {"a": 1})] and said == ["8 GB", " free"]
    assert sent[0]["stream"] is True and sent[1]["messages"][-1]["tool_call_id"] == "c1"


def test_a_tool_call_written_as_text_is_not_shown_as_words():
    srv = FakeOpenAI([{"role": "assistant", "content": '{"name": "memory", "arguments": {}}'},
                      {"role": "assistant", "content": "plenty"}])
    said = []
    try:
        a = LoydAgent(model="m", ollama_url=srv.url, api="openai", stream=True, tool_schemas=SCHEMA, execute=lambda n, x: "ok",
                      on_event=lambda k, d: said.append(d["text"]) if k == "delta" else None)
        assert a.run("ram?") == "plenty" and said == ["plenty"]
    finally:
        srv.close()
