"""LOYD_HOSTED=on: a copy run for someone else. Each test starts a real window with that
setting and tries to get at the machine or the network."""
import http.client
import json
import os
import socket
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def env_for(tmp_path, **extra):
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("LOYD_", "OLLAMA_"))}
    return {**keep, "LOYD_HOSTED": "on", "LOYD_BRAIN_DB": str(tmp_path / "brain.db"),
            "LOYD_AUDIT_LOG": str(tmp_path / "audit.jsonl"), "LOYD_MCP_TOKENS": "p:o:secrettoken",
            # settings that would add machine tools on an ordinary install
            "LOYD_KITS": "ops,netdiag", "LOYD_MODE": "operator", "LOYD_PROFILE": "standalone", **extra}


@pytest.fixture
def window(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "gui.py")], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env_for(tmp_path, LOYD_GUI_PORT=str(port)))
    cookie = {}

    def call(path, body=None):
        con = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        con.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body),
                    {"X-Hihi": "1", **cookie})
        r = con.getresponse()
        if r.getheader("Set-Cookie"):
            cookie["Cookie"] = r.getheader("Set-Cookie").split(";")[0]
        return r.status, json.loads(r.read())

    for _ in range(100):
        try:
            call("/healthz")
            break
        except OSError:
            time.sleep(0.05)
    assert call("/api/login", {"token": "secrettoken"})[0] == 200
    yield call
    proc.terminate()
    proc.wait(10)


def test_only_the_copys_own_tools_exist(window):
    names = {t["name"] for t in window("/api/tools?place=local")[1]["tools"]}
    assert "create_task" in names and "project_brief" in names
    assert not names & {"run_shell", "read_file", "write_file", "get_container_status", "run_in_tmux", "audit_tail",
                        "search_kb", "read_kb"}
    assert not [n for n in names if n.startswith(("ops_", "netdiag_", "gpu_"))]


def test_no_way_to_the_machine(window):
    status, out = window("/api/shell", {"place": "local", "command": "printenv", "confirmed": True})
    assert status != 200 and "secrettoken" not in json.dumps(out)
    for name, args in (("run_shell", {"command": "printenv"}), ("read_file", {"path": "/etc/hostname"}),
                       ("netdiag_http", {"url": "http://127.0.0.1"})):
        assert window("/api/tool", {"place": "local", "name": name, "args": args, "confirmed": True})[0] == 404
    assert window("/api/glance?place=local")[1] == {"parts": []}


def test_no_address_but_hihi(window):
    for url, token in (("http://127.0.0.1:1/mcp/", "hll_x"), ("https://example.com/mcp/", "hll_x"),
                       ("http://192.168.1.1/mcp/", "anything"), ("", "anything")):
        status, out = window("/api/places", {"name": "x", "url": url, "token": token})
        assert status == 403, (url, token, out)


def test_the_person_can_still_work(window):
    me = window("/api/me")[1]
    assert me["hosted"] and me["places"][0]["name"] == "My projects"
    info = window("/api/place?place=local")[1]
    assert [p["name"] for p in info["projects"]] == ["My first project"] and not info["shell"]
    pid = info["projects"][0]["id"]
    assert window("/api/tool", {"place": "local", "name": "create_task",
                                "args": {"project_id": pid, "title": "buy paper"}})[0] == 200
    assert "buy paper" in [t["title"] for t in window(f"/api/project?place=local&id={pid}")[1]["tasks"]]


def test_no_front_end_gets_the_machine_tools(tmp_path):
    """The MCP server and the terminal chat read the same table as the window."""
    code = ("import tools, json; print(json.dumps([sorted(tools._IMPL), "
            "tools.execute_tool('run_shell', {'command': 'id'})]))")
    out = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, env=env_for(tmp_path), text=True)
    names, ran = json.loads(out.strip().splitlines()[-1])
    assert "run_shell" not in names and ran.startswith("ERROR: unknown tool")


@pytest.mark.parametrize("extra", [{"LOYD_REMOTE": "root@box"}, {"LOYD_BRAIN_CMD": "true"}, {"LOYD_BRAIN_DB": ""}])
def test_it_refuses_to_start_half_closed(tmp_path, extra):
    run = subprocess.run([sys.executable, "-c", "import tools"], cwd=ROOT, env=env_for(tmp_path, **extra),
                         capture_output=True, text=True, timeout=60)
    assert run.returncode != 0 and "LOYD_HOSTED" in run.stderr
