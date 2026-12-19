"""MAP.md is the quick-glance page; these keep it from pointing at things that moved."""
import os
import re

import brain
import cli
import kb
import profiles

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP = open(os.path.join(ROOT, "MAP.md")).read()


def test_every_file_the_map_names_exists():
    paths = set(re.findall(r"`([A-Za-z0-9_./-]+\.(?:py|md|json|sh|jsonl)|[A-Za-z0-9_-]+/)`", MAP))
    assert len(paths) > 30
    missing = sorted(p for p in paths if not os.path.exists(os.path.join(ROOT, p)))
    assert missing == []


def test_every_brain_policy_and_profile_key_is_on_the_map():
    for pol in brain.POLICIES:
        assert pol in MAP, pol
    for var in profiles.KEYS.values():
        assert var in MAP, var


def test_slash_commands_the_map_mentions_exist(capsys):
    sess = cli.Session("m", "http://127.0.0.1:9", "claude-test", 4)
    cli.handle_slash("/help", sess)
    helptext = capsys.readouterr().out
    for cmd in set(re.findall(r"`(/[a-z]+)", MAP)) - {"/help"}:           # /help doesn't list itself
        assert cmd in helptext, cmd


def test_kb_notes_linked_from_the_map_are_searchable():
    assert "MAP.md" in kb.REPO_DOCS
    hits = kb.search("use-case menu which brain answers")
    assert any(h[1] == "MAP.md" for h in hits)
    for note in re.findall(r"`(kb/[a-z0-9_-]+\.md)`", MAP):
        assert os.path.isfile(os.path.join(ROOT, note)), note
