"""Claude at work in a room: deploy/desktop/loyd-work on the computer, and the window's /api/work.
Claude is faked with a small script that edits a file and says what it did."""
import importlib.machinery
import importlib.util
import json
import os
import socket
import shutil
import subprocess
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_loader = importlib.machinery.SourceFileLoader("loyd_work", os.path.join(ROOT, "deploy", "desktop", "loyd-work"))
work = importlib.util.module_from_spec(importlib.util.spec_from_loader("loyd_work", _loader))
_was, sys.dont_write_bytecode = sys.dont_write_bytecode, True
_loader.exec_module(work)
sys.dont_write_bytecode = _was

FAKE = """#!%s
import json, os, sys
json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": sys.stdin.read(), "env": dict(os.environ)}, open(os.environ["SAW"], "w"))
print(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "app.py"}}]}}), flush=True)
open("app.py", "a").write("def goodbye():\\n    return 'bye'\\n")
print(json.dumps({"type": "result", "subtype": "success", "result": "Added goodbye()."}), flush=True)
"""


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture
def box(tmp_path, monkeypatch):
    code = tmp_path / "code"
    repo = code / "garden"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "app.py").write_text("def hello():\n    return 'hi'\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "first")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@t")
    fake = tmp_path / "claude"
    fake.write_text(FAKE % sys.executable)
    fake.chmod(0o755)
    home = tmp_path / "hihi"
    home.mkdir()
    monkeypatch.setattr(work, "HIHI_HOME", str(home))
    monkeypatch.setenv("HIHI_WORK_DIRS", str(code))
    monkeypatch.setenv("HIHI_CLAUDE", str(fake))
    monkeypatch.setenv("SAW", str(tmp_path / "saw.json"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-metered")
    sock = tmp_path / "bridge" / "work.sock"
    monkeypatch.setenv("HIHI_WORK_SOCKET", str(sock))
    srv = work.listen(str(sock))
    threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
    yield {"repo": str(repo), "sock": str(sock), "saw": tmp_path / "saw.json", "code": code}
    srv.shutdown()
    srv.server_close()


def ask(box, req):
    s = socket.socket(socket.AF_UNIX)
    s.connect(box["sock"])
    s.sendall(json.dumps(req).encode() + b"\n")
    out = []
    with s.makefile("rb") as f:
        for line in f:
            out.append(json.loads(line))
    s.close()
    return out


def test_socket_is_the_owners_alone(box):
    assert oct(os.stat(box["sock"]).st_mode & 0o777) == "0o600"


def test_a_job_works_on_a_copy_and_keep_merges_it(box):
    assert [r["path"] for r in ask(box, {"op": "repos"})[0]["repos"]] == [box["repo"]]
    out = ask(box, {"op": "work", "repo": box["repo"], "ask": "Add goodbye()"})
    kinds = [e["kind"] for e in out]
    assert kinds == ["started", "tool", "done"], out
    done = out[-1]
    assert done["end"] == {"kind": "answer", "text": "Added goodbye()."}
    assert [f["name"] for f in done["changes"]["files"]] == ["app.py"] and "+def goodbye" in done["changes"]["files"][0]["text"]
    # Claude ran in the copy, read and edit only, on the plan, never an API key
    saw = json.loads(box["saw"].read_text())
    job = done["job"]
    assert saw["cwd"] == job["copy"] and job["copy"] != box["repo"]
    argv = saw["argv"]
    assert "--restricted" in argv and argv[argv.index("--tools") + 1] == "Read,Glob,Grep,Edit,Write"
    assert "--strict-mcp-config" in argv and argv[argv.index("--permission-prompts") + 1] == "none"
    assert "Bash" not in argv[argv.index("--tools") + 1] and "ANTHROPIC_API_KEY" not in saw["env"]
    assert "Add goodbye()" in saw["stdin"]
    # your checkout is untouched until Keep
    assert "goodbye" not in open(os.path.join(box["repo"], "app.py")).read()
    kept = ask(box, {"op": "keep", "id": job["id"]})[0]["job"]
    assert kept["state"] == "kept" and kept["kept_on"] == "main"
    assert "goodbye" in open(os.path.join(box["repo"], "app.py")).read()
    assert not os.path.exists(job["copy"]) and "loyd/" not in _git(box["repo"], "branch")


def test_throw_away_leaves_the_checkout_as_it_was(box):
    job = ask(box, {"op": "work", "repo": box["repo"], "ask": "Add goodbye()"})[-1]["job"]
    before = _git(box["repo"], "rev-parse", "HEAD")
    assert ask(box, {"op": "drop", "id": job["id"]})[0]["job"]["state"] == "dropped"
    assert _git(box["repo"], "rev-parse", "HEAD") == before and not os.path.exists(job["copy"])
    assert "loyd/" not in _git(box["repo"], "branch")


def test_keep_waits_for_a_clean_checkout(box):
    job = ask(box, {"op": "work", "repo": box["repo"], "ask": "Add goodbye()"})[-1]["job"]
    with open(os.path.join(box["repo"], "app.py"), "a") as f:
        f.write("# mine, not committed\n")
    said = ask(box, {"op": "keep", "id": job["id"]})[0]
    assert said["kind"] == "error" and "aren't committed" in said["text"]
    assert os.path.exists(job["copy"])


def test_hihilabs_own_code_and_other_folders_are_refused(box, tmp_path):
    _git(box["repo"], "remote", "add", "origin", "git@github-hihi-labs:hihilabs/hihi.labs.git")
    assert ask(box, {"op": "repos"})[0]["repos"][0]["never"] is True
    said = ask(box, {"op": "work", "repo": box["repo"], "ask": "x"})[0]
    assert said["kind"] == "error" and "hihilabs' own code" in said["text"]
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _git(elsewhere, "init", "-q")
    said = ask(box, {"op": "work", "repo": str(elsewhere), "ask": "x"})[0]
    assert said["kind"] == "error" and "code folders" in said["text"]
    said = ask(box, {"op": "work", "repo": str(box["code"]), "ask": "x"})[0]
    assert said["kind"] == "error" and "isn't one" in said["text"]


def test_the_window_runs_a_job_and_keeps_it(box, tmp_path, monkeypatch):
    import gui
    import tools
    from test_gui import Window
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:mastertoken,eve:r:viewtoken")
    monkeypatch.setenv("LOYD_GUI_WORK", box["sock"])
    monkeypatch.setattr(tools, "HOSTED", False)
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    srv = gui.Server(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    try:
        v = Window(srv.server_port)
        assert v.post("/api/login", token="viewtoken")[0] == 200
        assert v.get("/api/work/repos")[0] == 403 and v.get("/api/me")[1]["work"] is False
        w = Window(srv.server_port)
        assert w.post("/api/login", token="mastertoken")[0] == 200
        assert w.get("/api/me")[1]["work"] is True
        assert w.post("/api/work/start", place="local", id=1, ask="x")[0] == 400           # no repository yet
        assert w.post("/api/work/tie", place="local", id=1, repo=str(tmp_path))[0] == 400
        assert w.post("/api/work/tie", place="local", id=1, repo=box["repo"])[0] == 200
        run = w.post("/api/work/start", place="local", id=1, ask="Add goodbye()")[1]["run"]
        events, at = [], 0
        for _ in range(20):
            r = w.get(f"/api/work/run?run={run}&at={at}")[1]
            events += r["events"]
            at = r["at"]
            if r["done"]:
                break
        assert [e["kind"] for e in events] == ["started", "tool", "done"]
        assert events[1]["args"] == {"file_path": "app.py"}
        jobs = w.get("/api/work/jobs?place=local&id=1")[1]["jobs"]
        assert jobs[0]["state"] == "done" and jobs[0]["files"] == 1
        assert "+def goodbye" in w.get(f"/api/work/diff?job={jobs[0]['id']}")[1]["files"][0]["text"]
        assert w.post("/api/work/keep", job=jobs[0]["id"])[1]["job"]["state"] == "kept"
        assert "goodbye" in open(os.path.join(box["repo"], "app.py")).read()
    finally:
        srv.shutdown()


PI = """#!/usr/bin/python3
import json, os, sys
given = sys.stdin.read()
saw = {"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": given, "env": sorted(os.environ),
       "home": sorted(os.listdir(os.environ["HOME"])),
       "sees": [p for p in given.split() if p.startswith("/") and os.path.exists(p)]}
try:
    open(os.path.join(os.environ["HOME"], "escaped.txt"), "w").write("out")
    saw["escaped"] = True
except OSError:
    saw["escaped"] = False
say = lambda m: print(json.dumps(m), flush=True)
say({"type": "agent_start"})
say({"type": "tool_execution_start", "toolCallId": "c1", "toolName": "edit", "args": {"path": "app.py"}})
open("app.py", "a").write("def goodbye():\\n    return 'bye'\\n")
say({"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": json.dumps(saw)}]}})
say({"type": "agent_end", "messages": [], "willRetry": False})
"""


def _pi(box, tmp_path, monkeypatch, model):
    (tmp_path / "pibin").mkdir(exist_ok=True)
    fake = tmp_path / "pibin" / "pi"
    fake.write_text(PI)
    fake.chmod(0o755)
    monkeypatch.setenv("HIHI_PI", str(fake))
    if model:
        monkeypatch.setenv("HIHI_PI_MODEL", model)
    else:
        monkeypatch.delenv("HIHI_PI_MODEL", raising=False)
    monkeypatch.delenv("HIHI_PI_SUBSCRIPTION", raising=False)


def test_pi_takes_a_job_on_a_local_model_only(box, tmp_path, monkeypatch):
    _pi(box, tmp_path, monkeypatch, "anthropic/claude-sonnet-5")
    pi = [e for e in ask(box, {"op": "repos"})[0]["engines"] if e["id"] == "pi"][0]
    assert "could bill an API" in pi["off"]
    said = ask(box, {"op": "work", "repo": box["repo"], "ask": "x", "engine": "pi"})[0]
    assert said["kind"] == "error" and "could bill an API" in said["text"]
    monkeypatch.setenv("HIHI_PI_MODEL", "ollama/qwen3.5:4b")
    assert [e for e in ask(box, {"op": "repos"})[0]["engines"] if e["id"] == "pi"][0]["plan"] == "ollama/qwen3.5:4b"
    if not shutil.which("bwrap"):
        said = ask(box, {"op": "work", "repo": box["repo"], "ask": "x", "engine": "pi"})[-1]
        assert "bubblewrap" in json.dumps(said), said
        pytest.skip("bwrap isn't installed here: Pi needs its jail")
    out = ask(box, {"op": "work", "repo": box["repo"], "engine": "pi",
                    "ask": f"Add goodbye() {box['repo']}/app.py /etc/passwd {box['code']}"})
    assert [e["kind"] for e in out] == ["started", "tool", "done"], out
    assert out[1]["name"] == "Edit" and out[1]["args"] == {"path": "app.py"}
    assert out[-1]["end"]["kind"] == "answer" and out[-1]["job"]["engine"] == "pi"
    saw = json.loads(out[-1]["end"]["text"])
    argv = saw["argv"]
    assert saw["cwd"] == out[-1]["job"]["copy"] and "ANTHROPIC_API_KEY" not in saw["env"] and "SAW" not in saw["env"]
    # the jail: its home and /tmp are empty and thrown away; nothing it writes there reaches yours
    assert saw["sees"] == [] and saw["home"] in ([], [".pi"])
    assert not os.path.exists(os.path.join(work.HOME, "escaped.txt"))
    assert argv[argv.index("--tools") + 1] == "read,edit,write,grep,find,ls" and "bash" not in argv[argv.index("--tools") + 1]
    for flag in ("--no-session", "--no-extensions", "--no-skills", "--no-mcp", "--no-context-files"):
        assert flag in argv
    assert argv[argv.index("--model") + 1] == "ollama/qwen3.5:4b" and "Add goodbye()" in saw["stdin"]
    assert "goodbye" not in open(os.path.join(box["repo"], "app.py")).read()        # on the copy until Keep
    monkeypatch.setenv("HIHI_PI_MODEL", "anthropic/claude-sonnet-5")
    monkeypatch.setenv("HIHI_PI_SUBSCRIPTION", "on")                               # signed in with a plan
    assert "off" not in [e for e in ask(box, {"op": "repos"})[0]["engines"] if e["id"] == "pi"][0]
