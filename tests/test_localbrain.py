"""Loyd's own brain (localbrain.py): a standalone Loyd remembers things with no Hi Hi."""
import importlib
import json
import subprocess
import sys

import pytest

import localbrain as lb


@pytest.fixture
def brain(monkeypatch, tmp_path):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.delenv("LOYD_BRAIN_SEED", raising=False)
    return lambda name, args=None, ro=False: json.loads(lb.call(name, args or {}, ro))


def test_off_unless_a_db_is_set(monkeypatch):
    monkeypatch.delenv("LOYD_BRAIN_DB", raising=False)
    assert lb.install([], {}) == []


def test_first_boot_has_a_sample_project(brain):
    projects = brain("list_projects")["projects"]
    assert [p["name"] for p in projects] == ["Getting started", "My week"]
    b = brain("project_brief", {"project_id": projects[0]["id"]})
    assert b["memory"][0]["title"] == "How Loyd's memory works" and b["hard_stops"] == []


def test_empty_when_seed_is_off(brain, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_SEED", "off")
    assert brain("list_projects")["projects"] == []


def test_memory_same_title_updates_and_stops_show(brain):
    pid = brain("create_project", {"name": "Garage"})["created"]
    first = brain("create_project_memory", {"project_id": pid, "title": "Router", "content": "at .1"})
    again = brain("create_project_memory", {"project_id": pid, "title": "Router", "content": "at .254"})
    assert again["updated"] == first["created"]
    brain("create_project_memory", {"project_id": pid, "title": "STOP: no reboots", "content": "kids on Plex"})
    b = brain("project_brief", {"project_id": pid})
    assert [s["title"] for s in b["hard_stops"]] == ["STOP: no reboots"]
    assert brain("project_brief", {"project_id": pid, "expand": "router"})["expanded"]["content"] == "at .254"


def test_read_only_may_take_notes_but_not_plant_a_stop(brain):
    denied = lb.call("create_project_memory", {"project_id": 1, "title": "stop: halt", "content": "x"}, readonly=True)
    assert denied.startswith("DENIED: a hard stop")
    assert brain("create_project_note", {"project_id": 1, "text": "looked at disk"}, ro=True)["created"]


def test_tasks_handoffs_gaps_and_search(brain):
    tid = brain("create_task", {"project_id": 1, "title": "Back up the NAS", "priority": "high"})["created"]
    assert brain("update_task", {"task_id": tid, "status": "doing"})["status"] == "doing"
    assert brain("task_brief", {"task_id": tid})["task"]["status"] == "doing"
    brain("log_handoff", {"project_id": 1, "title": "NAS backup half done", "agent": "loyd", "next": "verify restore"})
    brain("log_gap", {"title": "no tool for SMART data", "project_id": 1})
    assert brain("list_open_gaps")["open_gaps"][0]["title"] == "no tool for SMART data"
    kinds = {r["kind"] for r in brain("search_history", {"query": "NAS"})["results"]}
    assert kinds == {"task", "handoff"}


def test_mistakes_come_back_as_errors_not_exceptions(brain):
    assert lb.call("project_brief", {"project_id": 99}).startswith("ERROR: no project 99")
    assert lb.call("update_task", {"task_id": 1, "status": "maybe"}).startswith("ERROR: status must be")
    assert lb.call("create_task", {"project_id": 1}).startswith("ERROR: bad arguments")
    assert lb.call("nope", {}).startswith("ERROR")


def test_export_has_everything(brain, tmp_path, monkeypatch):
    brain("create_project_note", {"project_id": 1, "text": "hello"})
    out = subprocess.run([sys.executable, lb.__file__, "export"], capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    assert data["format"] == "loyd-localbrain/1" and data["notes"][0]["text"] == "hello"


def _fresh_tools():
    for m in ("tools", "audit"):
        sys.modules.pop(m, None)
    return importlib.import_module("tools")


def test_tools_offers_the_local_brain_when_not_in_the_hive(brain, monkeypatch):
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    try:
        tools = _fresh_tools()
        assert not tools.HIVE and "project_brief" in tools.BRAIN_TOOLS and "log_gap" in tools.BRAIN_TOOLS
        out = tools.execute_tool("list_projects", {}, actor="mcp:dexter", readonly=True)
        assert json.loads(out)["projects"][0]["name"] == "Getting started"
    finally:
        sys.modules.pop("tools", None)


def test_a_box_set_to_join_the_hive_never_opens_a_second_memory(brain, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_CMD", "/bin/false")       # hive configured but not answering
    try:
        tools = _fresh_tools()
        assert tools.HIVE and tools.BRAIN_TOOLS == [] and "project_brief" not in tools._IMPL
    finally:
        monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
        sys.modules.pop("tools", None)


# ── changing and removing (2027-01-02) ───────────────────────────────────────

def test_a_project_is_renamed_archived_and_brought_back(brain):
    pid = brain("create_project", {"name": "Garage"})["created"]
    r = brain("update_project", {"project_id": pid, "name": "Workshop", "status": "archived"})
    assert r["name"] == "Workshop" and r["status"] == "archived" and r["was"] == {"name": "Garage", "status": "active"}
    assert [p["name"] for p in brain("list_projects", {"status": "archived"})["projects"]] == ["Workshop"]
    assert brain("update_project", {"project_id": pid, "status": "active"})["was"] == {"status": "archived"}
    assert lb.call("update_project", {"project_id": pid}).startswith("ERROR: nothing to change")
    assert lb.call("update_project", {"project_id": pid, "status": "gone"}).startswith("ERROR: status must be")


def test_a_task_is_reworded_moved_to_another_project_and_deleted(brain):
    a, b = (brain("create_project", {"name": n})["created"] for n in ("A", "B"))
    tid = brain("create_task", {"project_id": a, "title": "wire it"})["created"]
    nid = brain("create_project_note", {"project_id": a, "task_id": tid, "text": "red to red"})["created"]
    r = brain("update_task", {"task_id": tid, "title": "Wire the bench", "priority": "high", "project_id": b})
    assert r["was"] == r["status"] == "todo" and set(r["changed"]) == {"title", "priority", "project_id"}
    assert brain("get_project", {"project_id": b})["tasks"][0]["title"] == "Wire the bench"
    assert brain("task_brief", {"task_id": tid})["notes"][0]["text"] == "red to red"      # its note went with it
    assert brain("update_task", {"task_id": tid, "status": "done"})["changed"] == ["status"]   # the old call still works
    assert lb.call("update_task", {"task_id": tid}).startswith("ERROR: say what to change")
    gone = brain("delete_task", {"task_id": tid})
    assert gone["title"] == "Wire the bench" and gone["its_notes_moved_to_the_trash"] == 1
    assert brain("get_project", {"project_id": b})["tasks"] == [] and lb.call("task_brief", {"task_id": tid}).startswith("ERROR")
    assert lb._q("SELECT trashed FROM notes WHERE id=?", (nid,))[0]["trashed"]


def test_a_deleted_project_takes_what_was_in_it_and_leaves_a_copy(brain, tmp_path, monkeypatch):
    monkeypatch.setattr(lb, "_copied", {})
    keep = brain("create_project", {"name": "Keep"})["created"]
    brain("create_task", {"project_id": keep, "title": "stays"})
    pid = brain("create_project", {"name": "Doomed"})["created"]
    brain("create_task", {"project_id": pid, "title": "t"})
    brain("create_project_memory", {"project_id": pid, "title": "m", "content": "c"})
    brain("create_project_note", {"project_id": pid, "text": "n"})
    brain("log_handoff", {"project_id": pid, "title": "h", "agent": "me"})
    brain("log_gap", {"title": "g", "project_id": pid})
    lb.chat_save("andrew", "local", pid, "q", "a")
    lb._q("INSERT INTO project_rooms (place, project, board, created) VALUES ('local', ?, 'b1', 0)", (str(pid),), write=True)
    r = brain("delete_project", {"project_id": pid})
    assert r["name"] == "Doomed" and r["went_with_it"] == {"tasks": 1, "memories": 1, "notes": 1, "handoffs": 1, "gaps": 1}
    assert lb.call("project_brief", {"project_id": pid}).startswith("ERROR: no project")
    for table in ("tasks", "memories", "notes", "handoffs", "gaps", "chats"):
        assert not lb._q(f"SELECT 1 FROM {table} WHERE project_id=?", (pid,)), table
    assert not lb._q("SELECT 1 FROM project_rooms") and brain("search_history", {"query": "stays"})["results"]
    copies = [n for n in (tmp_path / "backups").iterdir() if "before-delete" in n.name]
    assert len(copies) == 1
    import sqlite3
    con = sqlite3.connect(copies[0])                                        # the copy is from before: it still has it
    assert con.execute("SELECT name FROM projects WHERE id=?", (pid,)).fetchone() == ("Doomed",)
    con.close()


def test_a_run_of_removals_shares_the_copy_made_before_the_first(brain, tmp_path, monkeypatch):
    monkeypatch.setattr(lb, "_copied", {})
    pid = brain("create_project", {"name": "P"})["created"]
    for n in range(15):                                                     # more than the 10 copies kept
        brain("delete_task", {"task_id": brain("create_task", {"project_id": pid, "title": f"t{n}"})["created"]})
    assert len([n for n in (tmp_path / "backups").iterdir() if "before-delete" in n.name]) == 1


def test_no_copy_no_removal(brain, monkeypatch):
    monkeypatch.setattr(lb, "_copied", {})
    pid = brain("create_project", {"name": "P"})["created"]

    def broken(*a, **k):
        raise RuntimeError("The backup copy didn't check out (disk), so it wasn't kept.")
    monkeypatch.setattr(lb.brainfile, "backup", broken)
    assert lb.call("delete_project", {"project_id": pid}).startswith("ERROR: The backup copy")
    assert brain("get_project", {"project_id": pid})["project"]["name"] == "P"


def test_one_thing_is_removed_by_kind_and_a_note_goes_to_the_trash(brain, monkeypatch):
    monkeypatch.setattr(lb, "_copied", {})
    pid = brain("create_project", {"name": "P"})["created"]
    mid = brain("create_project_memory", {"project_id": pid, "title": "Router", "content": "at .1"})["created"]
    nid = brain("create_project_note", {"project_id": pid, "text": "call the plumber"})["created"]
    eid = brain("add_event", {"title": "Dentist", "when": "2027-03-01 09:00"})["created"]
    iid = brain("save_idea", {"text": "a shed"})["saved_idea"]
    assert brain("delete_item", {"kind": "memory", "id": mid}) == {"deleted": mid, "kind": "memory", "what": "Router"}
    assert brain("delete_item", {"kind": "note", "id": nid})["moved_to_trash"] == nid
    assert brain("delete_item", {"kind": "event", "id": eid})["what"] == "Dentist"
    assert brain("delete_item", {"kind": "idea", "id": iid})["deleted"] == iid
    b = brain("project_brief", {"project_id": pid})
    assert b["memory"] == [] and b["recent_notes"] == []
    assert lb._q("SELECT trashed FROM notes WHERE id=?", (nid,))[0]["trashed"]        # Notes in the window brings it back
    assert lb.call("delete_item", {"kind": "note", "id": nid}).startswith("ERROR: no note")
    assert lb.call("delete_item", {"kind": "project", "id": pid}).startswith("ERROR: kind must be")
    own = lb._q("INSERT INTO notes (project_id, text, author, created) VALUES (0, 'mine', 'andrew', 1)", write=True)
    assert lb.call("delete_item", {"kind": "note", "id": own}).startswith("ERROR: no note")   # a person's own note is not Loyd's


def test_a_read_only_caller_cannot_put_away_or_remove(brain):
    pid = brain("create_project", {"name": "P"})["created"]
    tid = brain("create_task", {"project_id": pid, "title": "t"})["created"]
    for name, args in (("update_project", {"project_id": pid, "status": "archived"}), ("delete_project", {"project_id": pid}),
                       ("delete_task", {"task_id": tid}), ("delete_item", {"kind": "gap", "id": 1}),
                       ("update_task", {"task_id": tid, "title": "x"}), ("update_task", {"task_id": tid, "project_id": 1})):
        assert lb.call(name, args, True).startswith("DENIED"), name
    assert brain("update_task", {"task_id": tid, "status": "doing"}, ro=True)["status"] == "doing"


def test_the_id_must_be_the_one_they_named(brain):
    """localbrain.aimed: code, not the model, checks an id against the person's own words."""
    P = {n: brain("create_project", {"name": n})["created"] for n in ("Shed", "Shed Door", "Taxes 2026", "Try Me")}
    T = {(p, t): brain("create_task", {"project_id": P[p], "title": t})["created"] for p, t in (
        ("Shed Door", "buy screws"), ("Shed Door", "paint the door"), ("Shed", "buy screws"), ("Try Me", "Call Mom!"))}

    def proj(said, which, /, open=None, tool="delete_project", **more):
        return lb.aimed(tool, {"project_id": P[which], **more}, said, P.get(open))[0]

    def task(said, key, open=None, tool="delete_task", **more):
        return lb.aimed(tool, {"task_id": T[key], **more}, said, P.get(open))[0]

    assert proj("Delete the project Shed Door", "Shed Door") == "go"
    assert proj("delete shed door", "Shed") == "wrong" and proj("delete Shed", "Shed Door") == "wrong"     # not half a name
    assert proj("delete the Shed Door project", "Taxes 2026", open="Taxes 2026") == "wrong"
    assert proj("archive taxes", "Taxes 2026", tool="update_project", status="archived") == "go"            # part of a name
    assert proj("Archive this project", "Try Me", open="Try Me", tool="update_project", status="archived") == "go"
    assert proj("Archive this project", "Shed", open="Try Me", tool="update_project", status="archived") == "ask"
    assert proj("delete the Boat project", "Try Me", open="Try Me") == "ask"                                 # no such thing
    assert proj("Rename this project to Shed Door", "Try Me", open="Try Me", tool="update_project", name="Shed Door") == "go"
    assert proj("rename Try Me to Shed Door 2", "Shed Door", tool="update_project", name="Shed Door 2") == "wrong"
    assert proj("delete Shed and Try Me", "Shed") == proj("delete Shed and Try Me", "Try Me") == "go"

    assert task("delete the task paint the door", ("Shed Door", "paint the door")) == "go"
    assert task("delete the task paint the door", ("Try Me", "Call Mom!")) == "wrong"
    assert task("delete call mom", ("Try Me", "Call Mom!")) == "go"
    assert task("delete the screws task", ("Shed Door", "buy screws"), open="Shed Door") == "go"             # the one in this project
    assert task("delete buy screws", ("Shed Door", "buy screws"), open="Try Me") == "ask"                    # two of them, neither here
    assert task("delete it", ("Try Me", "Call Mom!"), open="Try Me") == "ask"
    assert task("delete all my tasks", ("Try Me", "Call Mom!"), open="Try Me") == "ask"
    assert task("move call mom to Shed", ("Try Me", "Call Mom!"), tool="update_task", project_id=P["Shed"]) == "go"
    assert task("anything", ("Try Me", "Call Mom!"), tool="update_task", status="done") == "go"              # only a tick
    mid = brain("create_project_memory", {"project_id": P["Shed"], "title": "Router", "content": "x"})["created"]
    assert lb.aimed("delete_item", {"kind": "memory", "id": mid}, "forget the router memory", None)[0] == "go"
    assert lb.aimed("delete_item", {"kind": "memory", "id": mid}, "forget that", None) == ("ask", f"memory {mid} “Router” in Shed")
    assert lb.aimed("delete_item", {"kind": "planet", "id": 1}, "x", None)[0] == "go"                         # the tool refuses it
    assert lb.aimed("delete_task", {"task_id": 999}, "x", None)[0] == "go"


def test_a_filtered_list_says_what_it_leaves_out(brain):
    a = brain("create_project", {"name": "Old boat"})["created"]
    brain("update_project", {"project_id": a, "status": "archived"})
    r = brain("list_projects", {"status": "active"})
    assert "Old boat" not in [p["name"] for p in r["projects"]] and r["not_listed"] == [{"id": a, "name": "Old boat", "status": "archived"}]
    assert "not_listed" not in brain("list_projects", {})
