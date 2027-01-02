"""Notes of your own (notes.py and its window endpoints): notebooks, tags, pins, search, the trash,
[[links]], who sees what, and that Loyd's tools never read a note that is in no project."""
import os
import re

import pytest

import gui
import localbrain
import notes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))


def pid():
    return localbrain.list_projects()["projects"][0]["id"]


def test_write_find_pin_tag_and_link():
    a = notes.save("andrew", None, "", "# Shed plan\n- [ ] buy screws\n- [x] measure\nsee [[Garden]]", "DIY, #yard yard")["id"]
    b = notes.save("andrew", None, "Garden", "tomatoes", "", pid())["id"]
    got = notes.get("andrew", a)
    assert got["title"] == "Shed plan" and got["tags"] == ["diy", "yard"] and got["project_id"] == 0
    assert got["links"] == {"garden": b}
    assert notes.get("andrew", b)["linked_from"] == [{"id": a, "title": "Shed plan"}]
    notes.pin("andrew", b)
    listed = notes.listing("andrew")
    assert [n["id"] for n in listed["notes"]] == [b, a]                 # pinned first
    assert {t["tag"] for t in listed["tags"]} == {"diy", "yard"}
    assert [x["id"] for x in listed["notebooks"]] == [0, pid()]
    assert [n["id"] for n in notes.listing("andrew", tag="yard")["notes"]] == [a]
    assert [n["id"] for n in notes.listing("andrew", find="SCREWS")["notes"]] == [a]
    assert [n["id"] for n in notes.listing("andrew", where="none")["notes"]] == [a]
    assert [n["id"] for n in notes.listing("andrew", where=str(pid()))["notes"]] == [b]
    assert [n["id"] for n in notes.listing("andrew", where="pinned")["notes"]] == [b]
    assert notes.listing("andrew", find="100%")["notes"] == []          # LIKE wildcards are only text


def test_a_note_in_no_project_is_its_writers_only_and_loyd_never_reads_it():
    mine = notes.save("andrew", None, "Diary", "secret words here")["id"]
    shared = notes.save("andrew", None, "Plan", "plan words here", "", pid())["id"]
    with pytest.raises(notes.Refused):
        notes.get("dexter", mine)
    assert [n["id"] for n in notes.listing("dexter")["notes"]] == [shared]
    assert localbrain.search_history("secret")["results"] == []
    assert localbrain.search_history("plan words")["results"][0]["id"] == shared
    brief = localbrain.project_brief(pid())
    assert brief["recent_notes"][0]["text"].startswith("Plan\nplan words")
    assert "secret" not in str(brief)


def test_project_notes_loyd_wrote_stay_out_of_the_notes_list():
    localbrain.create_project_note(pid(), "Loyd checked the disk", "loyd")
    assert notes.listing("andrew")["notes"] == []


def test_the_trash_keeps_a_note_until_it_is_deleted_for_good():
    n = notes.save("andrew", None, "Old", "gone soon", "", pid())["id"]
    notes.pin("andrew", n)
    notes.trash("andrew", n)
    assert notes.listing("andrew")["notes"] == [] and notes.listing("andrew")["trash"] == 1
    assert notes.listing("andrew", trash=True)["notes"][0]["pinned"] is False
    assert localbrain.search_history("gone soon")["results"] == []
    assert "gone soon" not in str(localbrain.project_brief(pid()))
    with pytest.raises(notes.Refused):
        notes.save("andrew", n, "Old", "edit in the trash")
    notes.restore("andrew", n)
    assert notes.listing("andrew")["notes"][0]["id"] == n
    with pytest.raises(notes.Refused):
        notes.forget("andrew", n)                                       # only from the trash
    notes.trash("andrew", n)
    assert notes.empty_trash("andrew") == 1 and notes.listing("andrew", trash=True)["notes"] == []


def test_a_save_from_a_stale_editor_is_refused_until_forced():
    made = notes.save("andrew", None, "Shop", "milk")
    notes.save("andrew", made["id"], "Shop", "milk, eggs", loaded=made["updated"])
    with pytest.raises(notes.Changed):
        notes.save("andrew", made["id"], "Shop", "milk, bread", loaded=made["updated"])
    notes.save("andrew", made["id"], "Shop", "milk, bread")
    assert notes.get("andrew", made["id"])["text"] == "milk, bread"


def test_shared_copies_are_listed_on_the_note():
    n = notes.save("andrew", None, "Trip", "bring tent")["id"]
    notes.mark_shared("andrew", n, "Camping  crew")
    got = notes.get("andrew", n)
    assert got["shared"] == 1 and got["shared_to"][0]["room"] == "Camping crew"


def test_bad_input_is_refused():
    for bad in (lambda: notes.get("andrew", 99), lambda: notes.get("andrew", "x"),
                lambda: notes.save("andrew", None, "t", "x", "", 999),
                lambda: notes.save("andrew", None, "t", "x" * (notes.MAX_TEXT + 1)),
                lambda: notes.listing("andrew", where="nowhere")):
        with pytest.raises(ValueError):
            bad()
    assert notes.save("andrew", None, "", "")["id"]                      # an empty one still gets a title
    assert notes.listing("andrew")["notes"][0]["title"].startswith("Note ")


def test_window_endpoints_need_a_sign_in_and_writes_need_an_operator():
    class H:
        _board, _notes, _operator = gui.Handler._board, gui.Handler._notes, staticmethod(gui.Handler._operator)
    with pytest.raises(gui.Oops):
        H()._notes({"operator": False}, lambda: notes.save("r", None, "t", "x"))
    assert H()._notes({"operator": False}, lambda: notes.listing("r"), False)["notes"] == []
    with pytest.raises(gui.Oops) as stale:
        H()._notes({"operator": True}, lambda: (_ for _ in ()).throw(notes.Changed("changed")))
    assert stale.value.status == 409
    assert gui.GETS["/api/notes"] is gui.Handler.note_list and gui.POSTS["/api/notes/save"] is gui.Handler.note_save


def test_the_notes_page_never_turns_text_into_html():
    with open(os.path.join(ROOT, "gui", "notes.js")) as f:
        js = f.read()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", js)
    with open(os.path.join(ROOT, "gui", "index.html")) as f:
        page = f.read()
    assert page.index('src="app.js"') < page.index('src="notes.js"') and 'id="show-notes"' in page


def test_a_share_file_leaves_out_the_trash():
    import share
    keep = notes.save("andrew", None, "Keep", "kept", "", pid())["id"]
    gone = notes.save("andrew", None, "Bin", "binned", "", pid())["id"]
    notes.trash("andrew", gone)
    got = share.read_projects([pid()])[0]["notes"]
    assert [n["id"] for n in got] == [keep]
