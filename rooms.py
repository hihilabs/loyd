"""Project rooms: a project points at one locked board on this Loyd, and that board is its room.

The plan (tasks, notes, where it stands) stays in the project, readable by your own Loyd so it can
help. The talk, hot links and files stay in the board, sealed on each phone, so not even this
Loyd can read them. This file keeps only the pointer between the two, plus what the board server
already knows without a key: how many notes, when the last one came, how many people are on it.

One project, one room; one board is the room of one project at most. A board that is deleted
takes its pointer with it. Stdlib only."""
import time

import localbrain


class Refused(ValueError):
    pass


def _q(sql, args=(), write=False):
    return localbrain._q(sql, args, write)


def _key(place, project):
    place, project = str(place or "").strip(), str(project or "").strip()
    if not place or not project or len(place) > 200 or len(project) > 200:
        raise Refused("Which project?")
    return place, project


def _board(board):
    board = str(board or "").strip().lower()
    rows = _q("SELECT id FROM locked_boards WHERE id=?", (board,)) if len(board) == 36 else []
    if not rows:
        raise Refused("That board isn't on this Loyd. Make the room from the Loyd app paired with this Loyd.")
    return board


def _about(board):
    """What the board server knows without opening anything."""
    notes = _q("SELECT COUNT(*) AS n, MAX(COALESCE(updated, created)) AS last FROM board_items "
               "WHERE board=? AND deleted=0", (board,))[0]
    people = _q("SELECT COUNT(*) AS n FROM board_members WHERE board=?", (board,))[0]["n"]
    last = notes["last"]
    return {"board": board, "notes": notes["n"], "people": people,
            "last": time.strftime("%Y-%m-%d", time.gmtime(last)) if last else None}


def get(place, project):
    """The project's room, or None. A pointer to a board that is gone is dropped here."""
    place, project = _key(place, project)
    rows = _q("SELECT r.board, b.id AS alive FROM project_rooms r LEFT JOIN locked_boards b ON b.id=r.board "
              "WHERE r.place=? AND r.project=?", (place, project))
    if not rows:
        return None
    if rows[0]["alive"] is None:
        _q("DELETE FROM project_rooms WHERE place=? AND project=?", (place, project), write=True)
        return None
    return _about(rows[0]["board"])


def tie(place, project, board, name="", by=""):
    """Make `board` this project's room. Tying it again to the same project changes nothing."""
    place, project = _key(place, project)
    board = _board(board)
    taken = _q("SELECT place, project, name FROM project_rooms WHERE board=?", (board,))
    if taken and (taken[0]["place"], taken[0]["project"]) != (place, project):
        raise Refused(f"That board is already the room of {taken[0]['name'] or 'another project'}.")
    _q("INSERT INTO project_rooms (place, project, board, name, set_by, created) VALUES (?,?,?,?,?,?) "
       "ON CONFLICT (place, project) DO UPDATE SET board=excluded.board, name=excluded.name, set_by=excluded.set_by",
       (place, project, board, str(name or "")[:200], str(by or "")[:200], time.time()), write=True)
    return _about(board)


def untie(place, project):
    """The project has no room any more. The board itself, and everything on it, stays."""
    place, project = _key(place, project)
    _q("DELETE FROM project_rooms WHERE place=? AND project=?", (place, project), write=True)


def listing():
    """Every project room on this Loyd, for the window's Ideas page: name, project and the counts."""
    rows = _q("SELECT r.board, r.place, r.project, r.name FROM project_rooms r JOIN locked_boards b ON b.id=r.board "
              "ORDER BY r.created DESC")
    return [{**_about(r["board"]), "place": r["place"], "project": r["project"], "name": r["name"]} for r in rows]


def of(board):
    """The project a board is the room of: {"place", "project", "name"}, or None."""
    rows = _q("SELECT place, project, name FROM project_rooms WHERE board=?", (str(board or "").lower(),))
    return {"place": rows[0]["place"], "project": rows[0]["project"], "name": rows[0]["name"]} if rows else None


def for_person(person):
    """Rooms on the boards this phone's person is on: board id to its project, for "Open the project"."""
    rows = _q("SELECT r.board, r.place, r.project, r.name FROM project_rooms r JOIN board_members m "
              "ON m.board=r.board WHERE m.person=?", (person,))
    return [{"board": r["board"], "place": r["place"], "project": r["project"], "name": r["name"]} for r in rows]
