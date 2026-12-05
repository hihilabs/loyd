"""cli.py: which calls get a y/N, the slash commands, and /update refusing a pinned
checkout. gpu_mode's confirm rule is in test_gpumode_tool.py; /good, /bad in test_trace.py."""
import os
import subprocess

import pytest

import audit
import cli


@pytest.fixture()
def sess():
    return cli.Session("qwen-test", "http://127.0.0.1:9", "claude-test", 4)


def test_should_confirm_write_tools_always():
    for name in cli.WRITE_TOOLS:
        assert cli.should_confirm(name, {})
    assert not cli.should_confirm("read_file", {"path": "/etc/hosts"})
    assert not cli.should_confirm("search_kb", {"query": "x"})


def test_should_confirm_shell_only_destructive_and_only_in_operator_mode(monkeypatch):
    monkeypatch.setattr(cli, "mode", lambda: "readonly")
    for name in ("run_shell", "run_in_tmux"):
        assert not cli.should_confirm(name, {"command": "rm -rf /tmp/x"})   # read-only refuses it anyway
    monkeypatch.setattr(cli, "mode", lambda: "operator")
    for name in ("run_shell", "run_in_tmux"):
        assert cli.should_confirm(name, {"command": "rm -rf /tmp/x"})
        assert not cli.should_confirm(name, {"command": "df -h"})
        assert not cli.should_confirm(name, {})


def test_slash_tools_lists_every_tool_and_marks_writes(sess, capsys):
    assert cli.handle_slash("/tools", sess) is None
    out = capsys.readouterr().out
    for s in cli.TOOL_SCHEMAS:
        assert s["function"]["name"] in out
    lines = {ln.split()[0].replace(cli.CYAN, "").replace(cli.RST, ""): ln for ln in out.splitlines() if ln.strip()}
    assert "confirm-gated" in lines["write_file"]
    assert "confirm-gated" not in lines["read_file"]


def test_slash_model_shows_and_swaps(sess, capsys):
    cli.handle_slash("/model", sess)
    assert "local brain = qwen-test" in capsys.readouterr().out
    cli.handle_slash("/model cogito:8b", sess)
    assert sess.agent.model == "cogito:8b"
    assert "local brain -> cogito:8b" in capsys.readouterr().out


def test_slash_audit(sess, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("LOYD_AUDIT_LOG", "off")
    cli.handle_slash("/audit", sess)
    assert "audit log empty or off" in capsys.readouterr().out
    monkeypatch.setenv("LOYD_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    audit.record("cli:t", "run_shell", {"command": "df -h"}, "ok")
    audit.record("cli:t", "run_shell", {"command": "rm x"}, "refused")
    audit.record("cli:t", "read_file", {"path": "/a"}, "ok")
    cli.handle_slash("/audit 2", sess)
    out = capsys.readouterr().out
    assert "df -h" not in out                                   # only the last 2
    assert "rm x" in out and "refused" in out and "read_file" in out
    cli.handle_slash("/audit", sess)
    assert "df -h" in capsys.readouterr().out


def test_slash_usage_unknown_help_and_exit(sess, capsys):
    cli.handle_slash("/local", sess)
    cli.handle_slash("/claude", sess)
    out = capsys.readouterr().out
    assert "usage: /local <question>" in out and "usage: /claude <question>" in out
    assert cli.handle_slash("/nope", sess) is None
    assert "unknown command '/nope'" in capsys.readouterr().out
    cli.handle_slash("/help", sess)
    out = capsys.readouterr().out
    for c in ("/local", "/claude", "/model", "/update", "/audit", "/tools", "/gpu", "/exit"):
        assert c in out
    for c in ("/exit", "/quit", "/q"):
        assert cli.handle_slash(c, sess) == "exit"


def _git(*a, cwd):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)


@pytest.fixture()
def checkout(tmp_path, monkeypatch):
    """A git checkout that cli thinks it lives in, with execv and `git pull` trapped."""
    home = tmp_path / "loyd"
    home.mkdir()
    _git("init", "-q", "-b", "main", cwd=home)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "one", cwd=home)
    monkeypatch.setattr(cli, "__file__", str(home / "cli.py"))
    monkeypatch.setattr(cli.os, "execv", lambda *a: pytest.fail("re-exec'd"))
    real, pulls = subprocess.run, []

    def run(cmd, *a, **kw):
        if "pull" in cmd:
            pulls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "Already up to date.\n", "")
        return real(cmd, *a, **kw)
    monkeypatch.setattr(cli.subprocess, "run", run)
    return home, pulls


def test_self_update_refuses_on_a_detached_head(checkout, capsys):
    home, pulls = checkout
    _git("checkout", "-q", "--detach", cwd=home)
    cli.self_update()
    out = capsys.readouterr().out
    assert "detached HEAD" in out and f"git -C {home} checkout main" in out
    assert pulls == []                                           # never pulled


def test_self_update_on_a_branch_pulls_and_stops_when_up_to_date(checkout, capsys):
    home, pulls = checkout
    cli.self_update()
    assert len(pulls) == 1 and "--ff-only" in pulls[0]
    assert "Already up to date" in capsys.readouterr().out       # and execv was not called


def test_self_update_outside_a_git_checkout(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "__file__", str(tmp_path / "cli.py"))
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: pytest.fail("ran git"))
    cli.self_update()
    assert "isn't a git checkout" in capsys.readouterr().out
    assert not os.path.exists(tmp_path / ".git")
