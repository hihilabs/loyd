"""
Loyd's memory file itself (2026-12-30): its version, safe updates, backups and restore.

Bedrock 3, "data that survives updates": a friend's whole life with Loyd is in brain.db
(LOYD_BRAIN_DB), so no new Loyd may lose it.

  * The file carries a schema version (SQLite's user_version). STEPS below takes it from one
    version to the next. Every step runs inside one transaction: all of it lands or none does.
  * Before a step runs on a file that holds anything, the file is copied to backups/ beside it
    and the copy is checked. No good copy, no update.
  * A file made by a newer Loyd is left alone. This one says so and stops, rather than guess.
  * backup, restore and check, from the command line (localbrain.py) or the Loyd window
    (Memory: Export and Restore). A restore checks the file first and backs up what is there.

Changing the file's shape (a new table, a new column): never edit a step that has shipped.
Append the next one to STEPS. tests/test_brainfile.py holds the fingerprint of every shipped
step and fails if one changes, and builds every older version to check it ends up the same as
a new file with its rows kept.

Backups: backups/brain-<UTC time>-v<version>-<why>.db, 0600, the newest LOYD_BRAIN_BACKUPS
(10) kept for each why. They sit on the same disk as the memory: a copy on another machine is
the backup circle (circle.py): sealed copies on friends' Loyds who lend space.

Stdlib only.
"""
import os
import re
import sqlite3
import tempfile
import time

HEADER = b"SQLite format 3\x00"

# ── the steps ────────────────────────────────────────────────────────────────
# Version 1 is the shape every file had on 2026-12-30, before files had a version: the tables
# of localbrain, ideas, assistant and reminders, and the three chats columns of 2026-12-28.
# CREATE ... IF NOT EXISTS, so it also adopts any file from before, and _fill_columns adds the
# columns an older file never got.
V1 = """
CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '',
  status TEXT DEFAULT 'active', created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, title TEXT NOT NULL,
  content TEXT NOT NULL, source TEXT DEFAULT '', created REAL, updated REAL, UNIQUE(project_id, title));
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, text TEXT NOT NULL,
  author TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, title TEXT NOT NULL,
  description TEXT DEFAULT '', priority TEXT DEFAULT 'medium', status TEXT DEFAULT 'todo', created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS handoffs (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, title TEXT NOT NULL,
  agent TEXT NOT NULL, kind TEXT DEFAULT 'handoff', status TEXT DEFAULT '', did TEXT DEFAULT '', state TEXT DEFAULT '',
  next TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS gaps (id INTEGER PRIMARY KEY, project_id INTEGER, title TEXT NOT NULL, detail TEXT DEFAULT '',
  status TEXT DEFAULT 'open', created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY, user TEXT NOT NULL, place TEXT NOT NULL, project_id INTEGER,
  q TEXT NOT NULL, a TEXT DEFAULT '', by TEXT DEFAULT 'Loyd', steps TEXT DEFAULT '[]', cleared INTEGER DEFAULT 0, created REAL,
  key TEXT DEFAULT '', thread INTEGER, sent INTEGER);
CREATE INDEX IF NOT EXISTS chats_where ON chats (user, place, project_id, id);
CREATE TABLE IF NOT EXISTS ideas (id INTEGER PRIMARY KEY, title TEXT NOT NULL, thought TEXT DEFAULT '',
  link TEXT DEFAULT '', status TEXT DEFAULT 'new', verdict TEXT DEFAULT '', summary TEXT DEFAULT '',
  why TEXT DEFAULT '', unsure TEXT DEFAULT '', plan TEXT DEFAULT '', checked_by TEXT DEFAULT '',
  checking REAL DEFAULT 0, check_note TEXT DEFAULT '', use_when TEXT DEFAULT '', revisit_on TEXT DEFAULT '',
  project_id INTEGER, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS idea_notes (id INTEGER PRIMARY KEY, idea_id INTEGER NOT NULL, text TEXT NOT NULL,
  author TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, title TEXT NOT NULL, starts TEXT NOT NULL,
  minutes INTEGER DEFAULT 60, location TEXT DEFAULT '', notes TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at TEXT NOT NULL,
  repeat TEXT DEFAULT '', kind TEXT DEFAULT 'reminder', off INTEGER DEFAULT 0, snooze TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS reminder_log (reminder INTEGER NOT NULL, day TEXT NOT NULL, what TEXT NOT NULL,
  PRIMARY KEY (reminder, day));
CREATE TABLE IF NOT EXISTS phone_events (title TEXT NOT NULL, starts TEXT NOT NULL, minutes INTEGER DEFAULT 60,
  all_day INTEGER DEFAULT 0, location TEXT DEFAULT '', calendar TEXT DEFAULT '');
"""


def _fill_columns(con, sql):
    """A table from an older Loyd may lack columns added since (CREATE IF NOT EXISTS never adds
    them). Add each missing one, as the new table has it."""
    model = sqlite3.connect(":memory:")
    try:
        for s in _statements(sql):
            model.execute(s)
        tables = [r[0] for r in model.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            have = {r[1] for r in con.execute(f'PRAGMA table_info("{t}")')}
            for _cid, name, kind, notnull, dflt, pk in model.execute(f'PRAGMA table_info("{t}")'):
                if name in have or pk:
                    continue
                col = f'"{name}" {kind}'
                if dflt is not None:
                    col += f" DEFAULT {dflt}"
                    if notnull:
                        col += " NOT NULL"
                con.execute(f'ALTER TABLE "{t}" ADD COLUMN {col}')
    finally:
        model.close()


# Version 2 (2026-12-30): locked boards served by this Loyd (boards.py). Sealed bytes and who
# is on which board; no key that opens them.
V2 = """
CREATE TABLE IF NOT EXISTS board_people (id INTEGER PRIMARY KEY, login TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  created REAL);
CREATE TABLE IF NOT EXISTS board_pairings (person INTEGER NOT NULL, digest TEXT NOT NULL UNIQUE, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS board_tokens (id INTEGER PRIMARY KEY, person INTEGER NOT NULL, label TEXT NOT NULL,
  digest TEXT NOT NULL UNIQUE, created REAL);
CREATE TABLE IF NOT EXISTS board_keys (person INTEGER PRIMARY KEY, person_id TEXT NOT NULL UNIQUE,
  enc_public TEXT NOT NULL, sign_public TEXT NOT NULL, recovery_blob TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS locked_boards (id TEXT PRIMARY KEY, owner INTEGER NOT NULL, name_data TEXT NOT NULL,
  name_epoch INTEGER DEFAULT 1, epoch INTEGER DEFAULT 1, needs_rotation INTEGER DEFAULT 0, seq INTEGER DEFAULT 0,
  created REAL);
CREATE TABLE IF NOT EXISTS board_members (board TEXT NOT NULL, person INTEGER NOT NULL, created REAL,
  PRIMARY KEY (board, person));
CREATE TABLE IF NOT EXISTS board_envelopes (board TEXT NOT NULL, epoch INTEGER NOT NULL, person INTEGER NOT NULL,
  sender INTEGER, sender_person TEXT, sealed TEXT NOT NULL, signature TEXT NOT NULL, PRIMARY KEY (board, epoch, person));
CREATE TABLE IF NOT EXISTS board_items (board TEXT NOT NULL, item TEXT NOT NULL, author INTEGER NOT NULL,
  author_person TEXT NOT NULL, epoch INTEGER NOT NULL, data TEXT NOT NULL, seq INTEGER NOT NULL,
  deleted INTEGER DEFAULT 0, created REAL, updated REAL, PRIMARY KEY (board, item));
CREATE INDEX IF NOT EXISTS board_items_seq ON board_items (board, seq);
"""


# Version 3 (2026-12-30): the numbers behind the weekly report (myweek.py). One row per day and
# measure (steps, sleep_minutes, screen_minutes, battery_low ...), and each week's report once
# it is written. A file that already holds projects also gets the My week starter project, so a
# person who started before it existed has it too; a new file gets it from the first-boot seed.
V3 = """
CREATE TABLE IF NOT EXISTS day_numbers (day TEXT NOT NULL, what TEXT NOT NULL, value REAL NOT NULL,
  PRIMARY KEY (day, what));
CREATE TABLE IF NOT EXISTS week_reports (week TEXT PRIMARY KEY, text TEXT NOT NULL, numbers TEXT DEFAULT '{}',
  created REAL);
"""


# Version 4 (2026-12-30): project rooms. A project points at one locked board on this Loyd, its
# room. Only the pointer lives here, with the project's name for the phone's "Open the project";
# what is said in the room stays sealed in board_items.
V4 = """
CREATE TABLE IF NOT EXISTS project_rooms (place TEXT NOT NULL, project TEXT NOT NULL, board TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL DEFAULT '', set_by TEXT NOT NULL DEFAULT '', created REAL, PRIMARY KEY (place, project));
"""


# Version 5 (2026-12-31): notes on a task. A note may name the task it is about; it is still a
# note on the task's project, so the project's notes show it too.
V5 = """
ALTER TABLE notes ADD COLUMN task_id INTEGER;
CREATE INDEX IF NOT EXISTS notes_task ON notes (task_id, id);
"""


# Version 6 (2027-01-01): invites to a locked board, sent by text. The board's maker keeps the
# secret on their phone; this file keeps only a hash of the part that lets a phone pair once, who
# used it, and that phone's proof, which only the maker's phone can check.
V6 = """
CREATE TABLE IF NOT EXISTS board_invites (id TEXT PRIMARY KEY, board TEXT NOT NULL, inviter INTEGER NOT NULL,
  digest TEXT NOT NULL UNIQUE, expires REAL NOT NULL, person INTEGER, proof TEXT, created REAL);
CREATE INDEX IF NOT EXISTS board_invites_board ON board_invites (board);
"""

# Step 7: files in a locked board's room. Each file is sealed on the phone in pieces with a key of its
# own, which rides inside a sealed note; this file keeps only the sealed pieces and their count.
V7 = """
CREATE TABLE IF NOT EXISTS board_files (board TEXT NOT NULL, file TEXT NOT NULL, author INTEGER NOT NULL,
  size INTEGER NOT NULL, chunks INTEGER NOT NULL, created REAL, PRIMARY KEY (board, file));
CREATE TABLE IF NOT EXISTS board_file_chunks (board TEXT NOT NULL, file TEXT NOT NULL, n INTEGER NOT NULL,
  data BLOB NOT NULL, PRIMARY KEY (board, file, n));
"""

# Step 8 (2027-01-02): notes of your own, like a notebook app (notes.py). A note with a title is a
# page in Notes; project 0 means in no project, which only its author sees. Tags are words with
# spaces between; trashed is when it went to the trash; shared lists the rooms a copy went to.
V8 = """
ALTER TABLE notes ADD COLUMN title TEXT DEFAULT '';
ALTER TABLE notes ADD COLUMN tags TEXT DEFAULT '';
ALTER TABLE notes ADD COLUMN pinned INTEGER DEFAULT 0;
ALTER TABLE notes ADD COLUMN updated REAL;
ALTER TABLE notes ADD COLUMN trashed REAL;
ALTER TABLE notes ADD COLUMN shared TEXT DEFAULT '';
CREATE INDEX IF NOT EXISTS notes_pages ON notes (author, project_id, updated);
"""

# Step 9 (2027-01-02): asks to connect (boards.py). Someone whose phone can reach this Loyd asks to
# be a person on it, and whoever runs it says yes or no. This file keeps a hash of the secret the
# asking phone made, the name they gave, the Tailscale login tailscale serve reported (if any), and,
# after a yes, which person they became and who said it.
V9 = """
CREATE TABLE IF NOT EXISTS board_asks (id TEXT PRIMARY KEY, digest TEXT NOT NULL, name TEXT NOT NULL,
  login TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'waiting',
  person INTEGER, answered_by INTEGER, created REAL NOT NULL, expires REAL NOT NULL);
"""


def _my_week_for_old_files(con, _sql):
    if con.execute("SELECT COUNT(*) FROM projects").fetchone()[0]:
        import myweek
        myweek.add_project(con)


# (sql, then python run after it or None, one line on what it does). Index + 1 = the version
# the step makes. Append only.
STEPS = [
    (V1, _fill_columns, "the shape of 2026-12-30: projects, memory, notes, tasks, handoffs, gaps, "
                        "chats, ideas, calendar, settings, reminders, phone calendar"),
    (V2, None, "locked boards this Loyd serves: people, phones, public keys, boards, sealed notes"),
    (V3, _my_week_for_old_files, "the weekly report: numbers by day, written reports, the My week project"),
    (V4, None, "project rooms: which locked board is each project's room"),
    (V5, None, "notes on a task: a note can name the task it is about"),
    (V6, None, "invites to a locked board, sent by text: a hash, who used it, their proof"),
    (V7, None, "files in a locked board's room: sealed pieces only"),
    (V8, None, "notes of your own: a title, tags, pinned, the trash, which rooms a copy went to"),
    (V9, None, "asks to connect: someone asks to be a person on this Loyd, its owner says yes or no"),
]
LATEST = len(STEPS)


class TooNew(RuntimeError):
    pass


# ── reading the file ─────────────────────────────────────────────────────────

def _statements(sql):
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                yield buf.strip()
            buf = ""
    if buf.strip():
        raise ValueError("a step ends in the middle of a statement")


def version(con):
    return con.execute("PRAGMA user_version").fetchone()[0]


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def shape(con):
    """What the file looks like: each table with its columns (by name), and each index. For comparing."""
    out = {}
    for t in sorted(_tables(con) - {"sqlite_sequence"}):
        out[t] = sorted(tuple(r[1:]) for r in con.execute(f'PRAGMA table_info("{t}")'))     # by name: added columns go last
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY name"):
        out["index " + name] = [tuple(r[1:]) for r in con.execute(f'PRAGMA index_info("{name}")')]
    return out


def _open_ro(path):
    return sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True, timeout=10)


def too_new_text(v):
    return (f"This memory file was made by a newer Loyd (file version {v}; this Loyd knows up to {LATEST}). "
            "It was left as it is. Update Loyd, or restore a backup made before the update.")


# ── bringing a file up to date ───────────────────────────────────────────────

def ensure(path):
    """Bring the file at path to LATEST, backing it up first when it holds anything. Safe to
    call from several programs at once (the MCP server, the window and the hive node share
    one file): the steps run under SQLite's write lock and the version is read again inside.
    Returns {"version", "from", "backup"}."""
    con = sqlite3.connect(path, timeout=30, isolation_level=None)
    try:
        start = version(con)
        if start == LATEST:
            return {"version": start, "from": start, "backup": None}
        if start > LATEST:
            raise TooNew(too_new_text(start))
        made = None
        if _tables(con):                                # something to lose: copy it first
            made = backup(path, f"before-v{LATEST}")
        con.execute("BEGIN IMMEDIATE")
        try:
            v = version(con)                            # another program may have done it meanwhile
            if v > LATEST:
                raise TooNew(too_new_text(v))
            for n in range(v + 1, LATEST + 1):
                sql, run, _note = STEPS[n - 1]
                for s in _statements(sql):
                    con.execute(s)
                if run:
                    run(con, sql)
                con.execute(f"PRAGMA user_version = {n}")
            con.execute("COMMIT")
        except BaseException as e:
            if con.in_transaction:
                con.execute("ROLLBACK")
            if isinstance(e, TooNew):
                raise
            where = f" A copy from before is {made}." if made else ""
            raise RuntimeError(f"Couldn't bring the memory file up to version {LATEST} ({e}). "
                               f"It was left as it was, at version {start}.{where}") from e
        return {"version": LATEST, "from": start, "backup": made}
    finally:
        con.close()


# ── backups ──────────────────────────────────────────────────────────────────

def backups_dir(path):
    return os.path.join(os.path.dirname(os.path.abspath(path)), "backups")


def _keep():
    try:
        return max(1, int(os.getenv("LOYD_BRAIN_BACKUPS", "") or 10))
    except ValueError:
        return 10


_NAME = re.compile(r"^brain-(\d{8}-\d{6})(?:-(\d+))?-v(\d+)-([a-z0-9-]+)\.db$")


def _order(name):
    m = _NAME.match(name)
    return (m.group(1), int(m.group(2) or 1))


def _ours(folder, why):
    """Backups made for this why, newest first."""
    return sorted((n for n in os.listdir(folder) if (m := _NAME.match(n)) and m.group(4) == why), key=_order, reverse=True)


def _quick_check(path):
    con = _open_ro(path)
    try:
        return con.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        con.close()


def backup(path, why="by-hand", folder=None, spare=None):
    """A checked copy of the file, made through SQLite so it is whole even while Loyd writes.
    Returns its path. Raises if the copy is not sound (and leaves nothing behind). spare: a
    backup that must outlive the pruning (the one being restored from)."""
    if not os.path.isfile(path):
        raise RuntimeError(f"There is no memory file at {path} to back up.")
    why = re.sub(r"[^a-z0-9-]+", "-", str(why).lower()).strip("-") or "by-hand"
    folder = folder or backups_dir(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    src = sqlite3.connect(path, timeout=30)
    try:
        v = version(src)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        name, n = f"brain-{stamp}-v{v}-{why}.db", 1
        while os.path.exists(os.path.join(folder, name)):
            n += 1
            name = f"brain-{stamp}-{n}-v{v}-{why}.db"
        final = os.path.join(folder, name)
        fd, part = tempfile.mkstemp(prefix=".brain-", suffix=".part", dir=folder)     # 0600
        os.close(fd)
        try:
            dst = sqlite3.connect(part)
            try:
                src.backup(dst)
            finally:
                dst.close()
            said = _quick_check(part)
            if said != "ok":
                raise RuntimeError(f"The backup copy didn't check out ({said}), so it wasn't kept.")
            same = _same_as_last(folder, why, part)
            if same:                                    # nothing changed since: keep the older copies
                return same
            os.replace(part, final)
        finally:
            if os.path.exists(part):
                os.unlink(part)
    finally:
        src.close()
    _prune(folder, why, spare)
    return final


def _same_as_last(folder, why, part):
    mine = _ours(folder, why)
    if not mine:
        return None
    last = os.path.join(folder, mine[0])
    if os.path.getsize(last) != os.path.getsize(part):
        return None
    with open(last, "rb") as a, open(part, "rb") as b:
        while True:
            x, y = a.read(1 << 20), b.read(1 << 20)
            if x != y:
                return None
            if not x:
                return last


def _prune(folder, why, spare=None):
    mine = _ours(folder, why)
    for old in mine[_keep():]:
        full = os.path.join(folder, old)
        if spare and os.path.abspath(spare) == os.path.abspath(full):
            continue
        try:
            os.unlink(full)
        except OSError:
            pass


def list_backups(path):
    folder = backups_dir(path)
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in names:
        m = _NAME.match(n)
        if not m:
            continue
        full = os.path.join(folder, n)
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        made = time.strftime("%Y-%m-%d %H:%M UTC", time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
        out.append({"name": n, "made": made, "version": int(m.group(3)), "why": m.group(4), "bytes": size})
    out.sort(key=lambda b: _order(b["name"]), reverse=True)
    return out


def backup_path(path, name):
    """The backup called name, only if it is one of ours (no other paths)."""
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError("No backup by that name.")
    full = os.path.join(backups_dir(path), name)
    if not os.path.isfile(full):
        raise ValueError("No backup by that name.")
    return full


# ── checking a file and restoring it ─────────────────────────────────────────

def check(path):
    """Is this a Loyd memory file this Loyd can take? Reads only. {"ok", "problem", ...}."""
    try:
        with open(path, "rb") as f:
            head = f.read(len(HEADER))
    except OSError as e:
        return {"ok": False, "problem": f"Can't read it: {e.strerror or e}."}
    if head != HEADER:
        return {"ok": False, "problem": "That isn't a Loyd memory file (not SQLite)."}
    try:
        con = _open_ro(path)
    except sqlite3.Error as e:
        return {"ok": False, "problem": f"It won't open: {e}."}
    try:
        said = con.execute("PRAGMA integrity_check").fetchone()[0]
        if said != "ok":
            return {"ok": False, "problem": f"It is damaged ({said})."}
        v = version(con)
        if v > LATEST:
            return {"ok": False, "problem": too_new_text(v), "version": v}
        tables = _tables(con)
        if "projects" not in tables:
            return {"ok": False, "problem": "It has no projects table, so it isn't a Loyd memory file."}
        odd = [r[0] for r in con.execute("SELECT type || ' ' || name FROM sqlite_master WHERE type IN ('trigger','view')")]
        if odd:                       # Loyd makes none; one could act on every later write
            return {"ok": False, "problem": f"It has things Loyd never makes ({', '.join(odd[:3])}), so it wasn't taken."}
        counts = {}
        for t in ("projects", "memories", "tasks", "notes", "ideas", "reminders", "chats"):
            if t in tables:
                counts[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        return {"ok": True, "version": v, "counts": counts}
    except sqlite3.Error as e:
        return {"ok": False, "problem": f"It won't read: {e}."}
    finally:
        con.close()


def restore(src, path):
    """Put the file at src in place of the memory at path. Checks src first, backs up what is
    there now, copies through SQLite (other programs reading it wait, they never see half a
    file), then brings it up to date. Returns {"counts", "version", "backup"}."""
    found = check(src)
    if not found["ok"]:
        raise ValueError(found["problem"])
    if os.path.exists(path) and os.path.samefile(src, path):
        raise ValueError("That is the memory file itself.")
    before = None
    if os.path.isfile(path):
        con = sqlite3.connect(path, timeout=30)
        try:
            has = bool(_tables(con))
        finally:
            con.close()
        if has:
            before = backup(path, "before-restore", spare=src)
    s = _open_ro(src)
    try:
        d = sqlite3.connect(path, timeout=30)
        try:
            s.backup(d)
        finally:
            d.close()
    finally:
        s.close()
    up = ensure(path)
    return {"counts": found["counts"], "version": up["version"], "from": found["version"],
            "backup": os.path.basename(before) if before else None}


def export_copy(path):
    """A checked copy in a new private temporary folder, for a download. The caller removes it."""
    folder = tempfile.mkdtemp(prefix="loyd-export-", dir=os.path.dirname(os.path.abspath(path)))
    return backup(path, "export", folder=folder)

