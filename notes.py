"""Notes of your own, like a notebook app (binsky 2027-01-02: "notes nooklike features").

They live in the notes table, the same one as a project's notes, so there is one notes store:
a note with a title is a page here. Its notebook is a project, or none (project 0).

  * In no project: only the person who wrote it sees it, and Loyd's tools never read it.
  * In a project: it is one of the project's notes, open to Loyd like the rest of them.
  * Sharing is one copy at a time into a room (the window seals it there); `shared` keeps which
    rooms got one, so the note can say so. Nothing here leaves this box by itself.

Tags are words, pinned notes come first, a deleted note goes to the trash first, and [[Another
note]] in the text links to that note, which then lists this one under "Linked from".
The table's columns are in brainfile.py (step 8)."""
import json
import re
import time

import localbrain

MAX_TITLE, MAX_TEXT, MAX_TAGS = 200, 100_000, 12
LINK = re.compile(r"\[\[([^\[\]\n]{1,200})\]\]")


class Refused(ValueError):
    pass


class Changed(Refused):
    pass


def _q(sql, args=(), write=False):
    return localbrain._q(sql, args, write)


# Whose notes a person sees: their own outside projects, and any page in a project.
SEEN = "n.title != '' AND ((n.project_id = 0 AND n.author = ?) OR n.project_id != 0)"


def tags_of(text):
    out = []
    for w in re.findall(r"[\w-]+", str(text or "").lower()):
        w = w.strip("-")[:32]
        if w and w not in out:
            out.append(w)
    return out[:MAX_TAGS]


def _notebook(project):
    if project in (None, "", 0, "0"):
        return 0
    try:
        pid = int(project)
    except (TypeError, ValueError):
        raise Refused("That isn't a project.")
    if not _q("SELECT 1 FROM projects WHERE id=?", (pid,)):
        raise Refused("That project isn't there any more.")
    return pid


def _row(user, pk, trashed=False):
    """A note this person sees. trashed: False = not in the trash, True = in it, None = either."""
    try:
        pk = int(pk)
    except (TypeError, ValueError):
        raise Refused("That note isn't there any more.")
    rows = _q(f"SELECT n.*, COALESCE(p.name, '') AS project FROM notes n LEFT JOIN projects p ON p.id = n.project_id "
              f"WHERE n.id=? AND {SEEN}", (pk, user))
    if not rows:
        raise Refused("That note isn't there any more.")
    binned = rows[0]["trashed"] is not None
    if trashed is False and binned:
        raise Refused("That note is in the trash.")
    if trashed is True and not binned:
        raise Refused("That note isn't in the trash.")
    return rows[0]


def _shared(r):
    try:
        got = json.loads(r.get("shared") or "[]")
    except ValueError:
        got = []
    return [s for s in got if isinstance(s, dict)]


def _card(r):
    text = " ".join((r["text"] or "").split())
    return {"id": r["id"], "title": r["title"], "snippet": text[:300], "tags": (r["tags"] or "").split(),
            "pinned": bool(r["pinned"]), "project_id": r["project_id"], "project": r.get("project") or "",
            "updated": r["updated"] or r["created"], "trashed": r["trashed"], "shared": len(_shared(r))}


def _like(word):
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def listing(user, where="all", tag="", find="", trash=False):
    """The notes list: `where` is all, pinned, none (in no project) or a project id."""
    sql, args = f"SELECT n.*, COALESCE(p.name, '') AS project FROM notes n LEFT JOIN projects p ON p.id = n.project_id WHERE {SEEN}", [user]
    sql += " AND n.trashed IS NOT NULL" if trash else " AND n.trashed IS NULL"
    where = str(where or "all")
    if where == "pinned":
        sql += " AND n.pinned = 1"
    elif where == "none":
        sql += " AND n.project_id = 0"
    elif where != "all":
        try:
            args.append(int(where))
        except ValueError:
            raise Refused("That isn't a notebook.")
        sql += " AND n.project_id = ?"
    tag = str(tag or "").strip().lower().lstrip("#")
    if tag:
        sql += " AND (' ' || n.tags || ' ') LIKE ? ESCAPE '\\'"
        args.append(_like(f" {tag} "))
    for w in str(find or "").lower().split()[:8]:
        sql += " AND (lower(n.title) LIKE ? ESCAPE '\\' OR lower(n.text) LIKE ? ESCAPE '\\' OR n.tags LIKE ? ESCAPE '\\')"
        args += [_like(w)] * 3
    sql += " ORDER BY n.trashed DESC" if trash else " ORDER BY n.pinned DESC, COALESCE(n.updated, n.created) DESC"
    rows = _q(sql + ", n.id DESC LIMIT 500", tuple(args))
    live = _q(f"SELECT n.project_id, n.tags, COALESCE(p.name, '') AS project FROM notes n "
              f"LEFT JOIN projects p ON p.id = n.project_id WHERE {SEEN} AND n.trashed IS NULL", (user,))
    books, tags = {}, {}
    for r in live:
        b = books.setdefault(r["project_id"], {"id": r["project_id"], "name": r["project"], "count": 0})
        b["count"] += 1
        for t in (r["tags"] or "").split():
            tags[t] = tags.get(t, 0) + 1
    in_trash = _q(f"SELECT COUNT(*) AS c FROM notes n WHERE {SEEN} AND n.trashed IS NOT NULL", (user,))[0]["c"]
    return {"notes": [_card(r) for r in rows],
            "notebooks": sorted(books.values(), key=lambda b: (b["id"] != 0, b["name"].lower())),
            "tags": [{"tag": t, "count": c} for t, c in sorted(tags.items(), key=lambda x: (-x[1], x[0]))],
            "trash": in_trash}


def get(user, pk):
    r = _row(user, pk, trashed=None)
    titles = {m.group(1).strip().lower() for m in LINK.finditer(r["text"] or "")}
    links = {}
    if titles:
        for t in _q(f"SELECT n.id, n.title FROM notes n WHERE {SEEN} AND n.trashed IS NULL", (user,)):
            low = t["title"].strip().lower()
            if low in titles and low not in links:
                links[low] = t["id"]
    back = [{"id": b["id"], "title": b["title"]} for b in
            _q(f"SELECT n.id, n.title FROM notes n WHERE {SEEN} AND n.trashed IS NULL AND n.id != ? "
               f"AND lower(n.text) LIKE ? ESCAPE '\\' ORDER BY n.updated DESC LIMIT 50",
               (user, r["id"], _like(f"[[{r['title'].strip().lower()}]]")))]
    return {**_card(r), "text": r["text"], "author": r["author"], "created": r["created"],
            "links": links, "linked_from": back, "shared_to": _shared(r)}


def save(user, pk=None, title="", text="", tags="", project=None, loaded=None):
    """A new note (pk None) or the whole of one again. `loaded` is the note's updated time as the
    editor loaded it: if another device saved since, nothing is written and the editor is told."""
    text = str(text or "").replace("\r\n", "\n").rstrip()
    if len(text) > MAX_TEXT:
        raise Refused(f"That note is too long for Loyd ({MAX_TEXT:,} characters at most).")
    title = " ".join(str(title or "").split())[:MAX_TITLE]
    if not title:
        first = next((line.strip().lstrip("#").strip() for line in text.split("\n") if line.strip()), "")
        title = first[:80] or time.strftime("Note %Y-%m-%d %H:%M")
    tags = " ".join(tags_of(tags))
    book, now = _notebook(project), time.time()
    if pk in (None, "", 0):
        nid = _q("INSERT INTO notes (project_id, text, author, created, title, tags, updated) VALUES (?,?,?,?,?,?,?)",
                 (book, text, user, now, title, tags, now), write=True)
        if book:
            localbrain._touch(book)
        return {"id": nid, "updated": now}
    r = _row(user, pk)
    if loaded is not None and abs(float(r["updated"] or r["created"] or 0) - float(loaded or 0)) > 0.001:
        raise Changed("This note changed on another device since you opened it.")
    _q("UPDATE notes SET title=?, text=?, tags=?, project_id=?, updated=? WHERE id=?",
       (title, text, tags, book, now, r["id"]), write=True)
    if book:
        localbrain._touch(book)
    return {"id": r["id"], "updated": now}


def pin(user, pk, on=True):
    r = _row(user, pk)
    _q("UPDATE notes SET pinned=? WHERE id=?", (1 if on else 0, r["id"]), write=True)


def trash(user, pk):
    r = _row(user, pk)
    _q("UPDATE notes SET trashed=?, pinned=0 WHERE id=?", (time.time(), r["id"]), write=True)


def restore(user, pk):
    r = _row(user, pk, trashed=True)
    _q("UPDATE notes SET trashed=NULL WHERE id=?", (r["id"],), write=True)


def forget(user, pk):
    """Gone for good: only from the trash."""
    r = _row(user, pk, trashed=True)
    _q("DELETE FROM notes WHERE id=?", (r["id"],), write=True)


def empty_trash(user):
    rows = _q(f"SELECT n.id FROM notes n WHERE {SEEN} AND n.trashed IS NOT NULL", (user,))
    for r in rows:
        _q("DELETE FROM notes WHERE id=?", (r["id"],), write=True)
    return len(rows)


def mark_shared(user, pk, room):
    """A copy went into a room (sealed by the window; this box never saw it open)."""
    r = _row(user, pk)
    room = " ".join(str(room or "").split())[:120] or "a room"
    got = (_shared(r) + [{"room": room, "at": time.time()}])[-20:]
    _q("UPDATE notes SET shared=? WHERE id=?", (json.dumps(got), r["id"]), write=True)
