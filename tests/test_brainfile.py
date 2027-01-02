"""Loyd's memory file (brainfile.py): it has a version, an update never loses it, and a backup
can always be put back. Every file here is a throwaway copy in tmp_path."""
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading

import pytest

import brainfile as bf
import localbrain as lb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A step that has shipped never changes: a friend's file already went through it. Add the next
# step to brainfile.STEPS and its fingerprint here.
SHIPPED = {1: "852ced4f21baf0e1", 2: "721a37f0af4094aa",   # first 16 hex of each step's SQL, as shipped
           3: "e56ab4dfe9dde133",                     # the weekly report (myweek.py)
           4: "b053d6c464ed5729",                     # project rooms (rooms.py)
           5: "54d92f42c499f3f7",                     # notes on a task
           6: "6f3a456a0c560bfd",                     # invites to a locked board (boards.py)
           7: "141efb80a5593861",                     # files in a room (boards.py)
           8: "b7b3147a35510d4e",                     # notes of your own (notes.py)
           9: "9b4c28ae700d7f6d"}                     # asks to connect (boards.py)


def fingerprint(n):
    return hashlib.sha256(bf.STEPS[n - 1][0].encode()).hexdigest()


def test_shipped_steps_never_change():
    for n, want in SHIPPED.items():
        assert fingerprint(n)[:16] == want, f"step {n} changed after it shipped: add a new step instead"
    assert bf.LATEST == len(SHIPPED), "a new step needs its fingerprint in SHIPPED"


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = tmp_path / "brain.db"
    monkeypatch.setenv("LOYD_BRAIN_DB", str(path))
    monkeypatch.delenv("LOYD_BRAIN_SEED", raising=False)
    monkeypatch.delenv("LOYD_BRAIN_BACKUPS", raising=False)
    return path


def fresh_shape(tmp_path):
    p = tmp_path / "model.db"
    bf.ensure(str(p))
    con = sqlite3.connect(p)
    try:
        return bf.shape(con)
    finally:
        con.close()


def shape_of(path):
    con = sqlite3.connect(path)
    try:
        return bf.shape(con)
    finally:
        con.close()


def ver(path):
    con = sqlite3.connect(path)
    try:
        return bf.version(con)
    finally:
        con.close()


# A file as Loyd made it before files had a version: chats without the 2026-12-28 columns, an
# idea board from before use_when and revisit_on, and no calendar or reminders at all.
OLD = """
CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '',
  status TEXT DEFAULT 'active', created REAL, updated REAL);
CREATE TABLE memories (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, title TEXT NOT NULL,
  content TEXT NOT NULL, source TEXT DEFAULT '', created REAL, updated REAL, UNIQUE(project_id, title));
CREATE TABLE chats (id INTEGER PRIMARY KEY, user TEXT NOT NULL, place TEXT NOT NULL, project_id INTEGER,
  q TEXT NOT NULL, a TEXT DEFAULT '', by TEXT DEFAULT 'Loyd', steps TEXT DEFAULT '[]', cleared INTEGER DEFAULT 0, created REAL);
CREATE TABLE ideas (id INTEGER PRIMARY KEY, title TEXT NOT NULL, thought TEXT DEFAULT '', link TEXT DEFAULT '',
  status TEXT DEFAULT 'new', project_id INTEGER, created REAL, updated REAL);
INSERT INTO projects (name, created, updated) VALUES ('Garage', 1, 1);
INSERT INTO memories (project_id, title, content) VALUES (1, 'Router', 'at .1');
INSERT INTO chats (user, place, q, a) VALUES ('andrew', 'local', 'hi', 'hello');
INSERT INTO ideas (title) VALUES ('solar shed');
"""


def make_old(path):
    con = sqlite3.connect(path)
    con.executescript(OLD)
    con.commit()
    con.close()


def test_a_new_file_starts_at_the_latest_version_with_the_sample(db):
    assert lb.call("list_projects", {}).count("Getting started") == 1
    assert ver(db) == bf.LATEST
    assert not (db.parent / "backups").exists()               # nothing to lose, so no copy


def test_a_file_from_before_versions_is_adopted_kept_and_backed_up_first(db, tmp_path):
    make_old(db)
    projects = json.loads(lb.call("list_projects", {}))["projects"]
    assert [p["name"] for p in projects] == ["Garage", "My week"]   # no sample on an old file, but My week
    assert ver(db) == bf.LATEST and shape_of(db) == fresh_shape(tmp_path)
    brief = json.loads(lb.call("project_brief", {"project_id": 1}))
    assert brief["memory"][0]["text"] == "at .1"
    assert [t["q"] for t in lb.chat_load("andrew", "local", None)] == ["hi"]
    (copy,) = bf.list_backups(str(db))
    assert copy["version"] == 0 and copy["why"] == f"before-v{bf.LATEST}"
    kept = db.parent / "backups" / copy["name"]
    assert oct(kept.stat().st_mode & 0o777) == "0o600"
    con = sqlite3.connect(kept)
    assert con.execute("SELECT title FROM ideas").fetchall() == [("solar shed",)]
    assert "use_when" not in {r[1] for r in con.execute("PRAGMA table_info(ideas)")}   # really the old one
    con.close()


def test_a_file_from_a_newer_loyd_is_left_alone(db):
    lb.call("list_projects", {})
    con = sqlite3.connect(db)
    con.execute(f"PRAGMA user_version = {bf.LATEST + 1}")
    con.commit()
    con.close()
    before = db.read_bytes()
    said = lb.call("list_projects", {})
    assert said.startswith("ERROR:") and "newer Loyd" in said
    with pytest.raises(bf.TooNew):
        bf.ensure(str(db))
    assert db.read_bytes() == before


def with_step(monkeypatch, sql, run=None):
    monkeypatch.setattr(bf, "STEPS", bf.STEPS + [(sql, run, "a test step")])
    monkeypatch.setattr(bf, "LATEST", len(bf.STEPS))


def test_a_next_step_moves_the_file_on_and_keeps_every_row(db, monkeypatch):
    pid = json.loads(lb.call("create_project", {"name": "Bike"}))["created"]
    lb.call("create_task", {"project_id": pid, "title": "pump tyres"})
    with_step(monkeypatch, "CREATE TABLE week_days (day TEXT PRIMARY KEY, steps INTEGER);\n"
                           "ALTER TABLE tasks ADD COLUMN due TEXT DEFAULT '';\n")
    got = json.loads(lb.call("get_project", {"project_id": pid}))
    assert [t["title"] for t in got["tasks"]] == ["pump tyres"]
    assert ver(db) == bf.LATEST == len(SHIPPED) + 1
    assert [b["why"] for b in bf.list_backups(str(db))] == [f"before-v{bf.LATEST}"]
    assert "week_days" in shape_of(db)


def test_a_step_that_fails_changes_nothing(db, monkeypatch):
    lb.call("list_projects", {})

    def boom(con, sql):
        raise sqlite3.OperationalError("disk is tired")
    with_step(monkeypatch, "CREATE TABLE half (x);\nALTER TABLE tasks ADD COLUMN due TEXT;\n", boom)
    said = lb.call("list_projects", {})
    assert said.startswith("ERROR:") and f"left as it was, at version {len(SHIPPED)}" in said and "backups" in said
    monkeypatch.setattr(bf, "STEPS", bf.STEPS[:-1])
    monkeypatch.setattr(bf, "LATEST", len(SHIPPED))
    assert ver(db) == len(SHIPPED) and "half" not in shape_of(db)
    assert "due" not in [c[0] for c in shape_of(db)["tasks"]]


def test_several_programs_opening_an_old_file_update_it_once(db):
    make_old(db)
    errors = []

    def go():
        try:
            bf.ensure(str(db))
        except Exception as e:                      # noqa: BLE001 - the test reports it
            errors.append(e)
    threads = [threading.Thread(target=go) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and ver(db) == bf.LATEST
    assert len(bf.list_backups(str(db))) >= 1


# ── backups ──────────────────────────────────────────────────────────────────

def test_a_backup_is_a_checked_private_copy_and_an_unchanged_one_is_not_repeated(db):
    lb.call("list_projects", {})
    first = bf.backup(str(db), "by-hand")
    assert bf.backup(str(db), "by-hand") == first           # nothing changed: no second copy
    assert bf.check(first)["ok"] and oct(os.stat(first).st_mode & 0o777) == "0o600"
    lb.call("create_project", {"name": "Shed"})
    second = bf.backup(str(db), "by-hand")
    assert second != first and [b["name"] for b in bf.list_backups(str(db))] == [os.path.basename(second),
                                                                                 os.path.basename(first)]
    assert not [n for n in os.listdir(db.parent / "backups") if n.endswith(".part")]


def test_old_backups_are_pruned_per_reason(db, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_BACKUPS", "2")
    lb.call("list_projects", {})
    keep = bf.backup(str(db), "before-update")
    for n in range(4):
        lb.call("create_project", {"name": f"p{n}"})
        bf.backup(str(db), "by-hand")
    kinds = [b["why"] for b in bf.list_backups(str(db))]
    assert kinds.count("by-hand") == 2 and kinds.count("before-update") == 1
    assert os.path.exists(keep)


def test_backup_names_are_ours_only(db):
    lb.call("list_projects", {})
    for bad in ("../brain.db", "/etc/passwd", "brain.db", None, "brain-20261230-000000-v1-x.db"):
        with pytest.raises(ValueError):
            bf.backup_path(str(db), bad)


# ── checking and restoring ───────────────────────────────────────────────────

def test_check_takes_only_a_sound_loyd_file(tmp_path):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"not a database at all, just some words" * 50)
    assert "not SQLite" in bf.check(str(junk))["problem"]
    other = tmp_path / "other.db"
    sqlite3.connect(other).executescript("CREATE TABLE photos (x); INSERT INTO photos VALUES (1);").close()
    assert "no projects table" in bf.check(str(other))["problem"]
    trap = tmp_path / "trap.db"
    bf.ensure(str(trap))
    sqlite3.connect(trap).executescript(
        "CREATE TRIGGER t AFTER INSERT ON memories BEGIN DELETE FROM projects; END;").close()
    assert "never makes" in bf.check(str(trap))["problem"]
    newer = tmp_path / "newer.db"
    bf.ensure(str(newer))
    sqlite3.connect(newer).execute(f"PRAGMA user_version = {bf.LATEST + 5}").connection.close()
    assert "newer Loyd" in bf.check(str(newer))["problem"]
    assert bf.check(str(tmp_path / "missing.db"))["ok"] is False


def test_restore_puts_a_backup_back_and_keeps_what_was_there(db):
    lb.call("create_project", {"name": "Before"})
    saved = bf.backup(str(db), "by-hand")
    lb.call("create_project", {"name": "After"})
    done = bf.restore(saved, str(db))
    names = [p["name"] for p in json.loads(lb.call("list_projects", {}))["projects"]]
    assert "Before" in names and "After" not in names
    assert done["backup"].endswith("-before-restore.db")
    undo = bf.backup_path(str(db), done["backup"])
    bf.restore(undo, str(db))                                   # and back again
    assert "After" in lb.call("list_projects", {})


def test_restoring_an_old_file_brings_it_up_to_date(db, tmp_path):
    lb.call("list_projects", {})
    old = tmp_path / "from-dexter.db"
    make_old(old)
    done = bf.restore(str(old), str(db))
    assert done["from"] == 0 and done["version"] == bf.LATEST and done["counts"]["projects"] == 1
    assert shape_of(db) == fresh_shape(tmp_path)


def test_a_bad_file_is_refused_and_the_memory_is_untouched(db, tmp_path):
    lb.call("create_project", {"name": "Mine"})
    before = db.read_bytes()
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"x" * 4096)
    with pytest.raises(ValueError):
        bf.restore(str(junk), str(db))
    with pytest.raises(ValueError):
        bf.restore(str(db), str(db))
    assert db.read_bytes() == before and bf.list_backups(str(db)) == []


def test_restoring_the_oldest_backup_never_prunes_it_first(db, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_BACKUPS", "1")
    lb.call("create_project", {"name": "One"})
    bf.backup(str(db), "before-restore")
    oldest = bf.list_backups(str(db))[0]["name"]
    lb.call("create_project", {"name": "Two"})
    bf.restore(bf.backup_path(str(db), oldest), str(db))
    assert "Two" not in lb.call("list_projects", {})


# ── by hand, and before an update ────────────────────────────────────────────

def run_cli(db, *args):
    env = {**os.environ, "LOYD_BRAIN_DB": str(db)}
    return subprocess.run([sys.executable, os.path.join(ROOT, "localbrain.py"), *args],
                          capture_output=True, text=True, env=env, cwd=ROOT)


def test_the_command_line_backs_up_lists_checks_and_restores(db):
    lb.call("create_project", {"name": "Kept"})
    made = run_cli(db, "backup").stdout.strip()
    assert os.path.isfile(made) and made.endswith("-by-hand.db")
    name = os.path.basename(made)
    assert name in run_cli(db, "backups").stdout
    assert json.loads(run_cli(db, "version").stdout)["version"] == bf.LATEST
    assert run_cli(db, "check", made).returncode == 0
    lb.call("create_project", {"name": "Gone"})
    r = run_cli(db, "restore", name)
    assert r.returncode == 0, r.stderr
    assert "Gone" not in lb.call("list_projects", {})
    assert run_cli(db, "restore", "nope.db").returncode == 1
    assert run_cli(db).returncode == 2 and "restore" in run_cli(db).stderr


def test_the_cli_update_backs_up_first_and_stops_when_it_cannot(db, monkeypatch, capsys):
    import cli
    lb.call("list_projects", {})
    assert cli.backup_brain() and [b["why"] for b in bf.list_backups(str(db))] == ["before-update"]
    monkeypatch.setattr(bf, "backup", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))
    assert cli.backup_brain() is False and "nothing was updated" in capsys.readouterr().out


FAKE_DOCKER = """#!/bin/sh
# $FAKE_EXEC / $FAKE_RUN: what `compose exec` / `compose run` print; "fail" = exit 1
case "$*" in
  *"compose exec"*) [ "$FAKE_EXEC" = fail ] && exit 1; echo "$FAKE_EXEC" ;;
  *"compose run"*)  [ "$FAKE_RUN" = fail ] && exit 1; echo "$FAKE_RUN" ;;
esac
"""


def hihi_update(tmp_path, exec_says, run_says):
    """Run the Loyd menu's update_loyd with a fake docker and git; returns (code, output, pulled)."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text(FAKE_DOCKER)
    (fake / "docker").chmod(0o755)
    stack = tmp_path / "stack"
    (stack / "data").mkdir(parents=True)
    (stack / "data" / "brain.db").write_bytes(b"x")
    src = open(os.path.join(ROOT, "deploy", "desktop", "hihi")).read()
    funcs = "\n".join(re.search(rf"^{f}\(\) \{{.*?^\}}", src, re.M | re.S).group(0)
                      for f in ("dc", "dq", "backup_brain", "get_update", "stale_self", "update_loyd"))
    script = (f'STACK={stack}; LOYD_DIR={tmp_path}; DOCKER=(docker)\n'
              'ok() { echo "OK $*"; }; bad() { echo "BAD $*"; }; warn() { :; }; say() { :; }\n'
              'git() { echo PULLED; }; gpu_refresh() { :; }; warm_up() { :; }; refresh_app() { :; }\n'
              f'{funcs}\nupdate_branch() {{ git pull; }}   # its own tests are in test_standalone_tuning\n'
              'update_loyd; echo "code=$?"\n')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}",
                              "FAKE_EXEC": exec_says, "FAKE_RUN": run_says}).stdout
    return out, "PULLED" in out


def test_the_hihi_menu_backs_up_before_it_updates(tmp_path):
    out, pulled = hihi_update(tmp_path, "/root/.loyd/backups/brain-20261230-010000-v1-before-update.db", "fail")
    assert "OK Memory backed up: data/backups/brain-20261230-010000-v1-before-update.db" in out and pulled


def test_the_hihi_menu_backs_up_a_stopped_loyd_too(tmp_path):
    out, pulled = hihi_update(tmp_path, "fail", "/root/.loyd/backups/brain-20261230-010000-v1-before-update.db")
    assert "OK Memory backed up" in out and pulled


def test_the_hihi_menu_does_not_update_without_a_backup(tmp_path):
    out, pulled = hihi_update(tmp_path, "fail", "fail")
    assert "BAD Couldn't back up his memory" in out and not pulled and "code=1" in out


def test_the_windows_menu_backs_up_before_it_updates():
    with open(os.path.join(ROOT, "deploy", "windows", "hihi.ps1")) as f:
        ps = f.read()
    assert "function Backup-Brain" in ps
    assert "if ((Backup-Brain) -and (Get-LoydCode))" in ps
