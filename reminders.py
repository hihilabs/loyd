"""Reminders, alarms and habits, plus what the owner's phone tells Loyd: its calendar and its
next clock alarm. The phone does the ringing, so this only says what should ring and when, and
takes back what the person tapped. Every time is the owner's own clock, as in assistant.py."""
import re
import time
from datetime import datetime, timedelta

import assistant
import localbrain

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at TEXT NOT NULL,
  repeat TEXT DEFAULT '', kind TEXT DEFAULT 'reminder', off INTEGER DEFAULT 0, snooze TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS reminder_log (reminder INTEGER NOT NULL, day TEXT NOT NULL, what TEXT NOT NULL,
  PRIMARY KEY (reminder, day));
CREATE TABLE IF NOT EXISTS phone_events (title TEXT NOT NULL, starts TEXT NOT NULL, minutes INTEGER DEFAULT 60,
  all_day INTEGER DEFAULT 0, location TEXT DEFAULT '', calendar TEXT DEFAULT '');
"""
WHEN = assistant.WHEN
REPEATS = ("", "daily", "weekdays", "weekly")
RING_DAYS = 7          # how far ahead the phone is told, so it keeps ringing with the server away
EVENT_LEAD = 10        # minutes before one of Loyd's own events


# ── reminders, alarms, habits ────────────────────────────────────────────────

def _get(rid):
    rows = localbrain._q("SELECT * FROM reminders WHERE id=? AND off=0", (int(rid),))
    if not rows:
        raise ValueError(f"no reminder {rid}. list_reminders shows the ids.")
    return rows[0]


def set_reminder(text, when, repeat="", kind="reminder"):
    text = str(text or "").strip()[:200]
    if not text:
        raise ValueError("a reminder needs some words")
    repeat = str(repeat or "").strip().lower()
    if repeat == "none":
        repeat = ""
    if repeat not in REPEATS:
        raise ValueError("repeat is daily, weekdays, weekly or nothing")
    kind = str(kind or "reminder").strip().lower()
    if kind not in ("reminder", "alarm", "habit"):
        raise ValueError("kind is reminder, alarm or habit")
    if kind == "habit" and not repeat:
        repeat = "daily"
    at = assistant._when(when)
    if not repeat and at <= assistant.now() - timedelta(minutes=1):
        raise ValueError(f"{at:%A %Y-%m-%d %H:%M} has already passed")
    rid = localbrain._q("INSERT INTO reminders (text, at, repeat, kind, created) VALUES (?,?,?,?,?)",
                        (text, at.strftime(WHEN), repeat, kind, time.time()), write=True)
    return {"set": rid, "text": text, "when": at.strftime("%A " + WHEN), "repeat": repeat, "kind": kind}


def cancel_reminder(id):
    row = _get(id)
    localbrain._q("UPDATE reminders SET off=1 WHERE id=?", (row["id"],), write=True)
    return {"cancelled": row["id"], "text": row["text"]}


def _falls_on(row, day):
    first = assistant._when(row["at"]).date()
    if day < first:
        return False
    repeat = row["repeat"]
    if not repeat:
        return day == first
    if repeat == "weekdays":
        return day.weekday() < 5
    if repeat == "weekly":
        return day.weekday() == first.weekday()
    return True


def _logged(rid):
    return {r["day"]: r["what"] for r in localbrain._q("SELECT day, what FROM reminder_log WHERE reminder=?", (rid,))}


def streak(row, today=None, log=None):
    """Times in a row it was done, counting back. Today not done yet doesn't break it."""
    today = today or assistant.now().date()
    log = _logged(row["id"]) if log is None else log
    first = assistant._when(row["at"]).date()
    run, day = 0, today
    while day >= first:
        if _falls_on(row, day):
            if log.get(day.isoformat()) == "done":
                run += 1
            elif day != today:
                break
        day -= timedelta(days=1)
    return run


def done_reminder(id, day=None):
    row = _get(id)
    day = str(day or assistant.now().date().isoformat())
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise ValueError("day looks like 2027-01-05")
    if not row["repeat"]:
        day = row["at"][:10]
    localbrain._q("INSERT OR REPLACE INTO reminder_log (reminder, day, what) VALUES (?,?,'done')",
                  (row["id"], day), write=True)
    localbrain._q("UPDATE reminders SET snooze='', off=? WHERE id=?", (0 if row["repeat"] else 1, row["id"]),
                  write=True)
    out = {"done": row["id"], "text": row["text"]}
    if row["kind"] == "habit":
        out["streak"] = streak(row)
    return out


def snooze_reminder(id, until):
    row = _get(id)
    at = assistant._when(until)
    localbrain._q("UPDATE reminders SET snooze=? WHERE id=?", (at.strftime(WHEN), row["id"]), write=True)
    return {"snoozed": row["id"], "until": at.strftime("%A " + WHEN)}


def list_reminders():
    """Everything still set, soonest first, with what happens today."""
    now = assistant.now()
    today = now.date()
    out = []
    for row in localbrain._q("SELECT * FROM reminders WHERE off=0"):
        log = _logged(row["id"])
        item = {"id": row["id"], "text": row["text"], "kind": row["kind"], "repeat": row["repeat"],
                "at": row["at"] if not row["repeat"] else row["at"][11:], "next": _next(row, now, log)}
        if row["kind"] == "habit":
            item["streak"] = streak(row, today, log)
            item["done_today"] = log.get(today.isoformat()) == "done"
        out.append(item)
    return {"now": now.strftime("%A " + WHEN), "reminders": sorted(out, key=lambda r: r["next"] or "9")}


def _next(row, now, log):
    if row["snooze"] and row["snooze"] > now.strftime(WHEN):
        return row["snooze"]
    if not row["repeat"]:
        return row["at"]                                  # overdue ones stay until done or cancelled
    for n in range(15):
        day = now.date() + timedelta(days=n)
        at = f"{day.isoformat()} {row['at'][11:]}"
        if _falls_on(row, day) and day.isoformat() not in log and at > now.strftime(WHEN):
            return at
    return ""


def rings(days=RING_DAYS):
    """What the phone should ring from now on."""
    now = assistant.now()
    stamp = now.strftime(WHEN)
    out = []

    def add(key, rid, day, at, text, kind, run=0):
        if at >= stamp:
            out.append({"key": key, "id": rid, "day": day, "at": at, "text": text, "kind": kind, "streak": run})

    for row in localbrain._q("SELECT * FROM reminders WHERE off=0"):
        log = _logged(row["id"])
        run = streak(row, now.date(), log) if row["kind"] == "habit" else 0
        for n in range(days):
            day = (now.date() + timedelta(days=n)).isoformat()
            if _falls_on(row, now.date() + timedelta(days=n)) and day not in log:
                add(f"r{row['id']}-{day}", row["id"], day, f"{day} {row['at'][11:]}", row["text"], row["kind"], run)
        if not row["repeat"] and assistant._when(row["at"]).date() >= now.date() + timedelta(days=days):
            add(f"r{row['id']}-{row['at'][:10]}", row["id"], row["at"][:10], row["at"], row["text"], row["kind"])
        if row["snooze"]:
            add(f"s{row['id']}", row["id"], row["snooze"][:10], row["snooze"], row["text"], row["kind"], run)
    for e in own_events(days):
        at = (assistant._when(e["starts"]) - timedelta(minutes=EVENT_LEAD)).strftime(WHEN)
        add(f"e{e['id']}-{e['starts']}", 0, at[:10], at, f"{e['title']} at {e['starts'][11:]}", "event")
    return sorted(out, key=lambda r: r["at"])[:100]


# ── the phone's side ─────────────────────────────────────────────────────────

def own_events(days=30):
    start = assistant.now().replace(hour=0, minute=0)
    return localbrain._q("SELECT id, title, starts, minutes, location FROM events WHERE starts>=? AND starts<? "
                         "ORDER BY starts", (start.strftime(WHEN), (start + timedelta(days=days)).strftime(WHEN)))


def _setting(key, value=None):
    if value is None:
        rows = localbrain._q("SELECT value FROM settings WHERE key=?", (key,))
        return rows[0]["value"] if rows else ""
    localbrain._q("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, str(value)), write=True)


def phone_events(start, end):
    """The phone's own calendar events that overlap [start, end)."""
    rows = localbrain._q("SELECT title, starts, minutes, all_day, location, calendar FROM phone_events "
                         "WHERE starts<? ORDER BY starts", (end.strftime(WHEN),))
    return [r for r in rows if assistant._when(r["starts"]) + timedelta(minutes=r["minutes"]) > start]


def phone_state():
    synced = _setting("phone_synced")
    if not _setting("phone_calendar"):
        return ("The phone's calendar is not connected. It connects in the My Hi Hi app on the phone: "
                "Phone calendar and alarms, then Allow.")
    hours = (time.time() - float(synced or 0)) / 3600
    return "Phone calendar connected." if hours < 24 else \
        f"Phone calendar last seen {int(hours // 24)} day(s) ago; open My Hi Hi on the phone."


def next_alarm():
    at = _setting("next_alarm")
    return at if at and at > assistant.now().strftime(WHEN) else ""


def _store_events(events):
    rows = []
    for e in events[:500]:
        try:
            starts = assistant._when(e["starts"]).strftime(WHEN)
            minutes = max(0, min(int(e.get("minutes", 60)), 60 * 24 * 31))
            title = str(e.get("title") or "(no title)").strip()[:200]
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        rows.append((title, starts, minutes, int(bool(e.get("all_day"))), str(e.get("location") or "")[:200],
                     str(e.get("calendar") or "")[:80]))
    with localbrain._LOCK:
        con = localbrain._connect()
        try:
            with con:                                     # all or nothing
                con.execute("DELETE FROM phone_events")
                con.executemany("INSERT INTO phone_events VALUES (?,?,?,?,?,?)", rows)
        finally:
            con.close()


def sync(body):
    """One exchange with the phone: take what was tapped and what's on it, say what to ring."""
    assistant.set_offset(body.get("ahead"))
    for a in (body.get("actions") or [])[:200]:
        try:
            if a.get("what") == "done":
                done_reminder(a["id"], a.get("day"))
            elif a.get("what") == "snooze":
                snooze_reminder(a["id"], a["until"])
        except (ValueError, TypeError, KeyError, AttributeError):
            continue                                      # cancelled since, or nonsense: nothing to do
    events = body.get("events")
    if isinstance(events, list):
        _store_events(events)
        _setting("phone_calendar", "1")
    elif body.get("calendar") is False:                   # they took the permission away
        _store_events([])
        _setting("phone_calendar", "")
    _setting("next_alarm", str(body.get("next_alarm") or "")[:16])
    _setting("phone_synced", time.time())
    return {"rings": rings(), "events": own_events(), "today": today()}


def today():
    """What the home screen widget shows: the next thing, one task, and today's habits."""
    nxt = assistant.what_next()
    habits = [{"id": r["id"], "text": r["text"], "streak": r["streak"], "done": r["done_today"],
               "day": assistant.now().date().isoformat()}
              for r in list_reminders()["reminders"] if r["kind"] == "habit"]
    return {"event": nxt["next_event"], "task": nxt["one_task"], "reminder": nxt["next_reminder"],
            "habits": habits[:4]}


# ── plain sentences, without the model ───────────────────────────────────────
# A small model gets times wrong. The everyday ones are read by the code instead; anything
# it isn't sure of goes to the model as before.

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_START = re.compile(r"^\W*(?:(?:hey|ok|okay)\W+)?(?:loyd\W+)?(?:please\s+)?"
                    r"(?:(?P<remind>remind me)|(?P<wake>wake me(?: up)?)|(?P<alarm>set (?:an |the )?alarm)|"
                    r"(?P<habit>(?:new |add (?:a )?)habit:?|habit:))(?!\w)", re.I)
_IN = re.compile(r"\bin\s+(\d{1,3}|an?|half an)\s*(min(?:ute)?s?|h(?:ou)?rs?|days?)\b", re.I)
_CLOCK = re.compile(r"(?:\bat\s+|\bfor\s+|@\s*)(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?(?!\w)|"
                    r"(?<![\w:])(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)(?!\w)|(?<![\w:])(\d{1,2}):(\d{2})(?![\w:])", re.I)
_NOON = re.compile(r"\b(?:at\s+)?(noon|midday|midnight)\b", re.I)
_REPEAT = re.compile(r"\b(every\s*day|each day|daily|every (?:morning|night|evening)|(?:on )?weekdays|"
                     r"every weekday|weekly|every week)\b|\bevery (%s)\b" % "|".join(_DAYS), re.I)
_DAY = re.compile(r"\b(today|tonight|tomorrow|(?:on |next )?(?:%s))\b" % "|".join(_DAYS), re.I)


def parse(text, now=None):
    """(text, datetime, repeat, kind) for a sentence like "remind me to stretch at 3pm", else None."""
    now = (now or assistant.now()).replace(second=0, microsecond=0)
    start = _START.match(text or "")
    if not start or len(text) > 240 or "\n" in text.strip():
        return None
    kind = "alarm" if start["wake"] or start["alarm"] else "habit" if start["habit"] else "reminder"
    rest, at, repeat, day = text[start.end():], None, "", None

    def take(match):
        nonlocal rest
        rest = rest[:match.start()] + " " + rest[match.end():]

    m = _IN.search(rest)
    if m:
        n = m[1].lower()
        n = 0.5 if n == "half an" else 1 if n in ("a", "an") else int(n)
        unit = m[2][0].lower()
        at = now + timedelta(minutes=n * {"m": 1, "h": 60, "d": 1440}[unit])
        take(m)
    m = _REPEAT.search(rest)
    if m:
        said = m[0].lower()
        if m[2]:
            repeat, day = "weekly", m[2].lower()
        else:
            repeat = "weekdays" if "weekday" in said else "weekly" if "week" in said else "daily"
        take(m)
    m = _DAY.search(rest)
    if m:
        day = m[1].lower().split()[-1]
        take(m)
    if at is None:
        hour = minute = None
        half = ""
        m = _NOON.search(rest)
        if m:
            hour, minute = (0 if m[1].lower() == "midnight" else 12), 0
            take(m)
        else:
            m = _CLOCK.search(rest)
            if m:
                g = m.groups()
                h, mi, half = (g[0], g[1], g[2]) if g[0] else (g[3], g[4], g[5]) if g[3] else (g[6], g[7], None)
                hour, minute, half = int(h), int(mi or 0), (half or "").lower().replace(".", "")
                if hour > 23 or minute > 59 or (half and not 1 <= hour <= 12):
                    return None
                take(m)
        if hour is None:
            return None                                    # no time said: let Loyd ask
        if half:
            hour = hour % 12 + (12 if half == "pm" else 0)
        date = now.date()
        if day == "tomorrow":
            date += timedelta(days=1)
        elif day in _DAYS:
            date += timedelta(days=(_DAYS.index(day) - date.weekday()) % 7)
        at = datetime(date.year, date.month, date.day, hour, minute)
        if not half and 1 <= hour <= 11 and kind != "alarm" and (day == "tonight" or (day in (None, "today") and at <= now)):
            later = at + timedelta(hours=12)              # "at 3", said at noon, is this afternoon
            if later > now:
                at = later
        if at <= now:
            if day == "today":
                return None
            at += timedelta(days=7 if day in _DAYS else 1)
    words = re.sub(r"\s+", " ", rest).strip(" ,.!?-:")
    words = re.sub(r"^(?:to|that|about)\s+|\s+(?:at|on|for)$", "", words, flags=re.I).strip(" ,.!?-:")
    if not words:
        if kind != "alarm":
            return None
        words = "Wake up" if start["wake"] else "Alarm"
    if kind == "habit" and not repeat:
        repeat = "daily"
    return words[0].upper() + words[1:], at, repeat, kind


def quick(text):
    """Set it from a plain sentence. Returns one line saying exactly what was set, or None."""
    found = parse(text)
    if not found:
        return None
    words, at, repeat, kind = found
    made = set_reminder(words, at.strftime(WHEN), repeat, kind)
    label = {"alarm": "Alarm", "habit": "Habit", "reminder": "Reminder"}[kind]
    when = {"": f"{at:%A} {at:%H:%M}", "daily": f"every day at {at:%H:%M}",
            "weekdays": f"weekdays at {at:%H:%M}", "weekly": f"every {at:%A} at {at:%H:%M}"}[repeat]
    return f"{label} {made['set']}: “{words}”, {when}."
