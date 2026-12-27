"""Project cards written from hihi for LLM project folders (scripts/export_folders.py)."""
import importlib.util
import json
import os

import pytest

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "export_folders.py")
spec = importlib.util.spec_from_file_location("export_folders", PATH)
ef = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ef)


def brief(pid, name="American Dnb", stop="Ask first.", title="How it deploys"):
    return {"project": name, "project_id": pid, "url": f"https://hihi/projects/{pid}/", "description": "A site",
            "hard_stops": [{"id": 7, "title": "STOP: prod", "text": stop}],
            "memory_index": [{"id": 9, "title": title, "updated": "2026-12-27"}]}


@pytest.fixture
def hihi(monkeypatch):
    briefs = {129: brief(129), 24: brief(24, "Community Playlist")}

    def call(tool, args):
        got = briefs.get(args["project_id"])
        return json.dumps(got) if got else "ERROR: hihilabs did not answer within 60 s"
    monkeypatch.setattr(ef.hihibrain, "call", call)
    return briefs


def test_cards_and_front_page_only_for_the_named_projects(hihi, tmp_path):
    changed, failed = ef.export(str(tmp_path), [129])
    assert failed == [] and os.listdir(tmp_path / "projects") == ["129-american-dnb.md"]
    text = (tmp_path / "projects" / "129-american-dnb.md").read_text()
    assert "STOP: prod" in text and "Ask first." in text and "9: How it deploys" in text
    front = (tmp_path / "CLAUDE.md").read_text()
    assert front == (tmp_path / "AGENTS.md").read_text() and "projects/129-american-dnb.md" in front
    assert "Community Playlist" not in front


def test_an_unchanged_run_writes_nothing(hihi, tmp_path):
    ef.export(str(tmp_path), [129])
    assert ef.export(str(tmp_path), [129]) == ([], [])


def test_a_silent_hihi_keeps_the_old_card(hihi, tmp_path):
    ef.export(str(tmp_path), [129, 24])
    del hihi[24]
    assert ef.export(str(tmp_path), [129, 24])[1] == [24]
    assert (tmp_path / "projects" / "24-community-playlist.md").exists()
    assert "24-community-playlist.md" in (tmp_path / "AGENTS.md").read_text()


def test_taking_a_project_off_the_list_removes_its_card(hihi, tmp_path):
    ef.export(str(tmp_path), [129, 24])
    ef.export(str(tmp_path), [129])
    assert os.listdir(tmp_path / "projects") == ["129-american-dnb.md"]


@pytest.mark.parametrize("leak", ["password: hunter2hunter2", "use ghp_abcdefghijklmnop1234", "Bearer abcdefghijklmnop"])
def test_text_that_looks_like_a_secret_is_withheld(hihi, tmp_path, leak):
    hihi[129] = brief(129, stop=leak, title=leak)
    ef.export(str(tmp_path), [129])
    text = (tmp_path / "projects" / "129-american-dnb.md").read_text()
    assert leak not in text and text.count(ef.WITHHELD) == 2
