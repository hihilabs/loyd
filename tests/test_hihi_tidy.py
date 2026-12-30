import importlib.machinery
import importlib.util
import os
import sys
import time

import pytest

_path = os.path.join(os.path.dirname(__file__), "..", "deploy", "desktop", "hihi-tidy")
_loader = importlib.machinery.SourceFileLoader("hihi_tidy", _path)
tidy = importlib.util.module_from_spec(importlib.util.spec_from_loader("hihi_tidy", _loader))
_was, sys.dont_write_bytecode = sys.dont_write_bytecode, True     # no __pycache__ beside the launchers
_loader.exec_module(tidy)
sys.dont_write_bytecode = _was

LATER = time.time() + 3 * tidy.FRESH


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HIHI_TIDY_STATE", str(tmp_path / "state"))
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Desktop").mkdir()
    return tmp_path


def put(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def names(plan):
    return {m["name"] for m in plan["moves"]}


def test_only_plain_loose_files_are_listed(home):
    d = home / "Downloads"
    put(d / "a.zip")
    for stays in (".hidden.zip", "app-firebase-adminsdk-1.json", "google-services.json", "server.pem",
                  "passwords.txt", "recovery-codes.pdf", "thing.desktop", "half.zip.part", "noext"):
        put(d / stays)
    put(d / "folder" / "inner.zip")
    os.symlink(d / "a.zip", d / "link.zip")
    assert names(tidy.plan(str(home), LATER)) == {"a.zip"}


def test_listing_changes_nothing_and_new_files_wait(home):
    f = put(home / "Downloads" / "a.zip")
    assert tidy.plan(str(home))["moves"] == []
    tidy.plan(str(home), LATER)
    assert f.exists() and not (home / "Downloads" / "Sorted").exists()


def test_projects_and_music_sets_are_left(home):
    put(home / "Desktop" / "set.als")
    put(home / "Desktop" / "kick.wav")
    put(home / "Downloads" / ".stfolder" / "x")
    put(home / "Downloads" / "a.zip")
    assert tidy.plan(str(home), LATER)["moves"] == []


def test_apply_never_overwrites_and_undo_puts_back(home):
    d = home / "Downloads"
    put(d / "a.zip", "new")
    old = put(d / "Sorted" / "Archives" / "a.zip", "old")
    done, skipped, _ = tidy.apply(str(home), tidy.plan(str(home), LATER))
    assert (done, skipped) == (1, [])
    assert old.read_text() == "old" and (old.parent / "a (2).zip").read_text() == "new"
    assert tidy.undo() == (1, [])
    assert (d / "a.zip").read_text() == "new" and old.read_text() == "old"
    assert tidy.undo() is None


def test_a_file_changed_after_the_list_stays(home):
    f = put(home / "Downloads" / "a.zip")
    p = tidy.plan(str(home), LATER)
    f.write_text("something else now")
    done, skipped, _ = tidy.apply(str(home), p)
    assert (done, skipped) == (0, ["a.zip"]) and f.exists()


def test_undo_will_not_replace_a_newer_file(home):
    f = put(home / "Downloads" / "a.zip", "first")
    tidy.apply(str(home), tidy.plan(str(home), LATER))
    f.write_text("second")
    back, stuck = tidy.undo()
    assert back == 0 and len(stuck) == 1 and f.read_text() == "second"


def test_a_doctored_list_cannot_reach_outside(home):
    put(home / "secret.zip")
    bad = {"moves": [{"folder": "Downloads", "name": "../secret.zip", "kind": "Archives", "size": 1, "mtime": 0}]}
    done, skipped, _ = tidy.apply(str(home), bad)
    assert done == 0 and skipped and (home / "secret.zip").exists()


def test_a_file_an_app_launcher_runs_stays(home):
    app = put(home / "Downloads" / "Tool Maker.AppImage")
    put(home / ".local/share/applications/tool.desktop", f'[Desktop Entry]\nExec="{app}" %u\n')
    assert tidy.plan(str(home), LATER)["moves"] == []


def test_loyds_guesses_only_reach_unknown_files_and_stay_on_the_list(home):
    d = home / "Downloads"
    put(d / "bracket.stl")
    put(d / "font.ttf")
    put(d / "weird.xyz")
    put(d / "my-api-key.txt")
    asked = []

    def guess(names):
        asked.extend(names)
        return {"bracket.stl": "3D", "font.ttf": "Fonts", "weird.xyz": "../../etc", "my-api-key.txt": "Documents"}
    p = tidy.plan(str(home), LATER, guess=guess)
    assert sorted(asked) == ["bracket.stl", "font.ttf", "weird.xyz"]      # never a key-like name
    got = {m["name"]: (m["kind"], m.get("guess")) for m in p["moves"]}
    assert got == {"bracket.stl": ("3D", True), "font.ttf": ("Fonts", True)}
    assert p["left"][tidy.UNKNOWN] == 1
    assert (d / "bracket.stl").exists()                                     # listing moves nothing
    done, skipped, _ = tidy.apply(str(home), p)
    assert done == 2 and (d / "Sorted" / "3D" / "bracket.stl").exists()


def test_a_guess_that_fails_leaves_the_rules_list(home):
    put(home / "Downloads" / "a.zip")
    put(home / "Downloads" / "b.stl")

    def broken(names):
        raise RuntimeError("model down")
    p = tidy.plan(str(home), LATER, guess=broken)
    assert names(p) == {"a.zip"} and p["left"][tidy.UNKNOWN] == 1


def test_launchers_sets_and_programs_are_never_guessed(home):
    put(home / "Desktop" / "Game.desktop")
    put(home / "Desktop" / "song.als")
    put(home / "Downloads" / "yt-dlp_linux").chmod(0o755)
    put(home / "Downloads" / "stems")
    asked = []
    tidy.plan(str(home), LATER, guess=lambda n: asked.extend(n) or {})
    assert asked == ["stems"]


def test_a_guessed_audio_file_beside_a_music_set_stays(home):
    put(home / "Desktop" / "song.als")
    put(home / "Desktop" / "deep fake stems")
    assert tidy.plan(str(home), LATER, guess=lambda n: {"deep fake stems": "Audio"})["moves"] == []
