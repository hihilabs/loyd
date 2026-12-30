"""A read-only caller must not get Loyd's tokens (2026-12-30).

Before this, `printenv LOYD_MCP_TOKENS` through a read-only token returned every token,
operator ones included."""
import os
import shutil
import subprocess

import pytest

import secretguard
import tools

TOKENS = "owner:o:op-secret-1234567890,mate:r:ro-secret-0987654321"
GUEST = dict(actor="mcp:mate", readonly=True)
CAN_DROP = hasattr(os, "geteuid") and os.geteuid() == 0 and shutil.which("setpriv")


@pytest.fixture
def box(monkeypatch):
    monkeypatch.setenv("LOYD_MCP_TOKENS", TOKENS)
    monkeypatch.setenv("LOYD_HIVE_KEY", "hive-key-abcdef123456")
    monkeypatch.setattr(tools, "_REMOTE", "")
    monkeypatch.setattr(tools, "_REMOTE_RO", "")
    monkeypatch.setattr(tools, "_MODE", "readonly")
    monkeypatch.setattr(tools, "_drop_cache", [])
    monkeypatch.setattr(tools, "_RO_USER", "off")


@pytest.fixture
def dropped(box, monkeypatch):
    if not CAN_DROP:
        pytest.skip("needs root and setpriv")
    monkeypatch.setattr(tools, "_RO_USER", "65534")
    assert tools._ro_drop(), "root with setpriv should be able to drop"


@pytest.fixture
def server():
    """A process whose real environment holds the tokens, like loyd_mcp.py."""
    p = subprocess.Popen(["sleep", "60"], env={**os.environ, "LOYD_MCP_TOKENS": TOKENS})
    yield p.pid
    p.kill()
    p.wait()


def _no_secret(text):
    for s in ("op-secret-1234567890", "ro-secret-0987654321", "hive-key-abcdef123456"):
        assert s not in text, text
    return text


def test_guest_environment_has_no_tokens(box):
    _no_secret(tools.execute_tool("run_shell", {"command": "printenv; echo $LOYD_MCP_TOKENS"}, **GUEST))


def test_owner_keeps_his_own_environment(box):
    out = tools.execute_tool("run_shell", {"command": "printenv LOYD_MCP_TOKENS"}, actor="cli:me")
    assert "op-secret-1234567890" in out


def test_secret_places_are_refused(box, server):
    for cmd in (f"cat /proc/{server}/environ", "cat /proc/1/environ", "cat deploy/standalone/.env",
                "ls ~/.ssh", "cat /root/.loyd/gui-places.json", "tail /root/.loyd/audit.jsonl"):
        assert tools.execute_tool("run_shell", {"command": cmd}, **GUEST).startswith("REFUSED"), cmd
    out = tools.execute_tool("read_file", {"path": f"/proc/{server}/environ"}, **GUEST)
    assert out.startswith("REFUSED")
    assert not tools.execute_tool("run_shell", {"command": "ls deploy/standalone/env.example"}, **GUEST) \
        .startswith("REFUSED")


def test_whatever_gets_through_is_hidden(box, tmp_path):
    f = tmp_path / "copy.txt"
    f.write_text(f"LOYD_MCP_TOKENS={TOKENS}\n")
    out = _no_secret(tools.execute_tool("read_file", {"path": str(f)}, **GUEST))
    assert secretguard.MARK in out


def test_dropped_guest_cannot_read_the_server_environment(dropped, server):
    # A glob gets round the pattern; the unprivileged user is what stops it.
    out = _no_secret(tools.execute_tool("run_shell", {"command": f"id -u; tr '\\0' '\\n' < /proc/{server}/env*on"},
                                        **GUEST))
    assert out.startswith("65534") and "Permission denied" in out


def test_dropped_guest_cannot_read_private_files(dropped):
    os.makedirs("/tmp/loyd-sg-test", exist_ok=True)
    path = "/tmp/loyd-sg-test/places.txt"
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write("other machine token: zz-other-token-zz\n")
    try:
        assert "zz-other-token-zz" not in tools.execute_tool("read_file", {"path": path}, **GUEST)
        assert "zz-other-token-zz" in tools.execute_tool("read_file", {"path": path}, actor="cli:me")
    finally:
        shutil.rmtree("/tmp/loyd-sg-test")


def test_isolation_is_reported(box, monkeypatch):
    assert tools.readonly_isolation().startswith("WARNING")
    monkeypatch.setattr(tools, "_REMOTE_RO", "loyd-ro@tokyo7")
    assert "loyd-ro@tokyo7" in tools.readonly_isolation()


def test_values_and_clean_env():
    env = {"LOYD_MCP_TOKENS": TOKENS, "PATH": "/bin", "LOYD_BRAIN_CMD": "ssh -i /k root@1.2.3.4 mcp",
           "SHORT_KEY": "abc"}
    assert "op-secret-1234567890" in secretguard.values(env)
    assert "abc" not in secretguard.values(env)
    assert secretguard.clean_env(env) == {"PATH": "/bin"}
