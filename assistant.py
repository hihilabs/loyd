"""The owner's own calendar, idea dump and "what next", kept in Loyd's brain. Tool names match
Hi Hi's (calendar_agenda, add_event, move_event, save_idea, what_next). It starts empty."""
import json
import re
import time
from datetime import datetime, timedelta, timezone

import ideas
import localbrain

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, title TEXT NOT NULL, starts TEXT NOT NULL,
  minutes INTEGER DEFAULT 60, location TEXT DEFAULT '', notes TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
WHEN = "%Y-%m-%d %H:%M"           # always the owner's own clock


def set_offset(minutes):
    """Minutes the owner's clock is ahead of UTC, as their window reports it."""
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        return
    if -14 * 60 <= minutes <= 14 * 60:
        localbrain._q("INSERT INTO settings (key, value) VALUES ('utc_offset', ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(minutes),), write=True)


def now():
    rows = localbrain._q("SELECT value FROM settings WHERE key='utc_offset'")
    off = timedelta(minutes=int(rows[0]["value"])) if rows else timedelta()
    return (datetime.now(timezone.utc) + off).replace(tzinfo=None)


def _when(text):
    text = str(text or "").strip().replace("T", " ")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text += " 09:00"
    try:
        return datetime.strptime(text[:16], WHEN)
    except ValueError:
        raise ValueError("when looks like 2027-01-05 14:30, on the owner's clock")


def _minutes(value):
    try:
        return max(5, min(int(value), 24 * 60))
    except (TypeError, ValueError):
        return 60


def calendar_agenda(days=7):
    try:
        days = max(1, min(int(days), 90))
    except (TypeError, ValueError):
        days = 7
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = localbrain._q("SELECT id, title, starts, minutes, location, notes FROM events "
                         "WHERE starts>=? AND starts<? ORDER BY starts",
                         (start.strftime(WHEN), (start + timedelta(days=days)).strftime(WHEN)))
    import reminders                                    # it builds on this module
    rows += [{**e, "from": "phone"} for e in reminders.phone_events(start, start + timedelta(days=days))]
    return {"today": start.strftime("%A %Y-%m-%d"), "events": sorted(rows, key=lambda e: e["starts"]),
            "phone": reminders.phone_state()}


def add_event(title, when, minutes=60, location="", notes=""):
    title = str(title or "").strip()[:200]
    if not title:
        raise ValueError("an event needs a title")
    at = _when(when)
    eid = localbrain._q("INSERT INTO events (title, starts, minutes, location, notes, created) VALUES (?,?,?,?,?,?)",
                        (title, at.strftime(WHEN), _minutes(minutes), str(location or "")[:200],
                         str(notes or "")[:2000], time.time()), write=True)
    return {"created": eid, "title": title, "when": at.strftime("%A " + WHEN)}


def move_event(id, when, minutes=None):
    rows = localbrain._q("SELECT id, title, starts, minutes FROM events WHERE id=?", (int(id),))
    if not rows:
        raise ValueError(f"no event {id}. calendar_agenda shows the ids.")
    at = _when(when)
    localbrain._q("UPDATE events SET starts=?, minutes=? WHERE id=?",
                  (at.strftime(WHEN), _minutes(minutes) if minutes else rows[0]["minutes"], int(id)), write=True)
    return {"moved": int(id), "title": rows[0]["title"], "was": rows[0]["starts"], "when": at.strftime("%A " + WHEN)}


def save_idea(text):
    pk = ideas.add(thought=text)
    return {"saved_idea": pk, "title": ideas.get(pk)["title"]}


def what_next():
    """One thing, not a list: the next event within a day, and one task to pick up."""
    import reminders
    at = now()
    event = None
    rows = localbrain._q("SELECT id, title, starts, minutes, location FROM events WHERE starts>=? AND starts<? "
                         "ORDER BY starts",
                         ((at - timedelta(days=1)).strftime(WHEN), (at + timedelta(days=1)).strftime(WHEN)))
    rows += [{**e, "from": "phone"} for e in reminders.phone_events(at, at + timedelta(days=1)) if not e["all_day"]]
    for e in sorted(rows, key=lambda e: e["starts"]):
        if _when(e["starts"]) + timedelta(minutes=e["minutes"]) > at:      # still on, or still to come
            event = e
            break
    task = localbrain._q(
        "SELECT t.id, t.title, t.status, p.name project FROM tasks t JOIN projects p ON p.id=t.project_id "
        "WHERE t.status IN ('doing','todo') AND p.status='active' ORDER BY t.status!='doing', "
        "CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, t.created LIMIT 1")
    soon = (at + timedelta(days=1)).strftime(WHEN)
    due = next((r for r in reminders.list_reminders()["reminders"] if r["next"] and r["next"] < soon), None)
    return {"now": at.strftime("%A " + WHEN), "next_event": event, "one_task": task[0] if task else None,
            "next_reminder": due, "next_alarm": reminders.next_alarm()}


# ── brain dump ───────────────────────────────────────────────────────────────
# A small model files one thing and then says it filed them all. So for a dump it only
# sorts, into JSON, and the filing is done here.
DUMP = re.compile(r"^\W*(?:(?:ok|okay|so)\W+)?(?:brain\W?)?dump\b\W*", re.I)
SORT = (
    "Split what the person said into separate items. Reply with the word LIST on its own line, then a JSON "
    'array and nothing else. Each item: {"kind": "event" | "task" | "idea", "title": "a few words", '
    '"when": "YYYY-MM-DD HH:MM"}. "event" has a day and time and gets "when". "task" is something to do. '
    '"idea" is a maybe or a some day. One item for each thing: commas separate different things. '
    "Anything with both a day and a time is an event, even when it is a chore. For example "
    "'pay rent monday 8am, dishes' is an event with a when, then a task. Never add items they did not say.")


def sort_dump(text, ask):
    """File every item of a dump. ask(system, said) -> (answer, model). Returns lines that say
    exactly what was filed."""
    today = now()
    localbrain.create_project_note(_inbox(), "Dump: " + text[:6000])      # nothing said is ever lost
    days = ", ".join(f"{(today + timedelta(days=n)):%A} is {(today + timedelta(days=n)):%Y-%m-%d}" for n in range(8))
    items = []
    for _try in range(2):
        answer, _model = ask(SORT, f"Today: {days}.\n<said>\n{text[:6000]}\n</said>")
        found = re.search(r"\[.*\]", answer, re.S)
        try:
            items = [i for i in json.loads(found.group(0), strict=False) if isinstance(i, dict)] if found else []
        except ValueError:
            items = []
        if items:
            break
    lines = []
    for item in items[:20]:
        title = str(item.get("title") or "").strip()[:200]
        if not title:
            continue
        kind = item.get("kind")
        if kind == "event":
            try:
                made = add_event(title, item.get("when"))
                lines.append(f"Calendar: “{title}”, {made['when']}")
                continue
            except ValueError:
                kind = "task"                           # no usable time: keep it as something to do
        if kind == "idea":
            save_idea(title)
            lines.append(f"Idea: “{title}”")
        else:
            localbrain.create_task(_inbox(), title)
            lines.append(f"Task in Inbox: “{title}”")
    return lines


def _inbox():
    for p in localbrain.list_projects()["projects"]:
        if p["name"] == "Inbox" and p["status"] == "active":
            return p["id"]
    return localbrain.create_project("Inbox", "Things caught on the fly, to sort later.")["created"]
