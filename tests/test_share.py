"""share.py makes a copy for someone else: only what was named, no secrets, nothing changed."""
import hashlib
import json

import pytest

import audit
import localbrain
import share

TOKEN = "f3" * 24


@pytest.fixture
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_BRAIN_SEED", "off")
    monkeypatch.setenv("LOYD_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "owner:o:my-own-odd-token")
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    a = localbrain.create_project("Shared <work>")["created"]
    b = localbrain.create_project("Private")["created"]
    localbrain.create_project_memory(a, "STOP: <script>alert(1)</script>", "never do that")
    localbrain.create_project_memory(a, "Login", f"password: hunter2hunter2 and {TOKEN} and my-own-odd-token")
    localbrain.create_project_memory(a, "Key", "-----BEGIN OPENSSH PRIVATE KEY-----\nabcdefg")
    localbrain.create_project_memory(a, "Words", "the skateboarding-tricks list stays")
    localbrain.create_task(a, "Check the disk")
    localbrain.create_project_memory(b, "Hidden", "do-not-share-this")
    audit.record("cli:me", "run_shell", {"command": f"curl -H 'Authorization: Bearer {TOKEN}' x"}, "ok")
    return a, b


def test_only_named_projects_and_no_secrets(brain, tmp_path, capsys):
    out = tmp_path / "s.html"
    assert share.main(["--projects", str(brain[0]), "--activity", "--details", "--out", str(out)]) == 0
    page = out.read_text()
    assert "Check the disk" in page and "skateboarding-tricks" in page and "run_shell" in page
    for gone in ("do-not-share-this", "hunter2", TOKEN, "my-own-odd-token", "abcdefg", "<script>alert"):
        assert gone not in page
    assert hashlib.sha256(out.read_bytes()).hexdigest() in capsys.readouterr().err


def test_activity_is_opt_in_and_arguments_opt_in_again(brain):
    assert "activity" not in share.build([brain[0]])[0]
    rows = share.build([brain[0]], activity=True)[0]["activity"]
    assert rows[0]["tool"] == "run_shell" and "args" not in rows[0]


def test_json_output_and_memory_unchanged(brain, tmp_path):
    before = (tmp_path / "brain.db").read_bytes()
    out = tmp_path / "s.json"
    share.main(["--projects", str(brain[0]), "--out", str(out)])
    assert json.loads(out.read_text())["format"] == share.FORMAT
    assert (tmp_path / "brain.db").read_bytes() == before


def test_needs_named_projects_and_an_existing_memory(brain, tmp_path, monkeypatch):
    for argv in ([], ["--projects", "99"], ["--projects", "x"]):
        with pytest.raises(SystemExit):
            share.main(argv)
    missing = tmp_path / "none.db"
    monkeypatch.setenv("LOYD_BRAIN_DB", str(missing))
    with pytest.raises(SystemExit):
        share.main(["--list"])
    assert not missing.exists()
