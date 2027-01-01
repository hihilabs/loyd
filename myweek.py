"""My week (2026-12-30): a weekly report on the phone's health and the owner's own health.

Every Loyd starts with a project called My week. The Loyd app sends a few numbers with each phone
sync (reminders.sync): battery, storage, screen time and, once the person allows it, daily
totals from Android's Health Connect (steps, sleep, resting heart rate, workouts). Weight, mood
and water can be told to Loyd in chat (log_day). On Monday morning, on the owner's clock, the
week before is written up: what changed since the week before that, and at most two things
worth trying. It is saved, a note in My week says it is ready, and the phone rings it once.

The report is built from the numbers by plain rules, so it works with no model at all.

Private by design: daily totals only, never raw readings; they stay in this Loyd's own memory
file. A read-only caller (a shared audit copy, a hive job) can't read them (localbrain.call),
and forget_my_numbers wipes them. Not medical advice, and the report says so.

Stdlib only. Its tables are in brainfile.py (version 3).
"""
import json
import time
from datetime import date, datetime, timedelta

import assistant
import localbrain

PROJECT = "My week"
REPORT_AT = (8, 0)          # Monday, 08:00 on the owner's clock
KEEP_DAYS = 400             # day numbers older than this are dropped
RING_HOURS = 24             # how long after writing a report the phone may still ring it

# what -> (lowest, highest) a day's value may be; anything outside is a reading error, dropped.
RANGES = {
    "steps": (0, 150_000), "sleep_minutes": (0, 24 * 60), "resting_hr": (25, 220),
    "exercise_minutes": (0, 24 * 60), "screen_minutes": (0, 24 * 60),
    "battery_low": (0, 100), "battery_hot": (-20, 80), "free_gb": (0, 100_000), "up_hours": (0, 24 * 365 * 5),
    "weight": (1, 1500), "mood": (1, 5), "water": (0, 60),
}
HEALTH = ("steps", "sleep_minutes", "resting_hr", "exercise_minutes")
LOGGABLE = {"weight": "a number, in the unit they use (kg or lb)", "mood": "1 (low) to 5 (great)",
            "water": "glasses"}
HEALTH_STATES = ("ok", "not_allowed", "no_health_connect", "old_android")


# ── the starter project ──────────────────────────────────────────────────────

def add_project(con):
    """Adds My week on this connection (the caller commits). Once: a person who archived or
    renamed it keeps it that way."""
    if con.execute("SELECT 1 FROM settings WHERE key='myweek_project'").fetchone():
        return
    now = time.time()
    oldest = con.execute("SELECT MIN(updated) FROM projects").fetchone()[0]
    listed = min(now, oldest or now) - 1                  # listed last: their own projects stay on top
    pid = con.execute("INSERT INTO projects (name, description, created, updated) VALUES (?,?,?,?)",
                      (PROJECT, "A short report every Monday morning: how your phone is doing and how you are "
                                "doing, compared with the week before. Ask Loyd \"how was my week\" any day.",
                       now, listed)).lastrowid
    con.execute("INSERT INTO memories (project_id, title, content, source, created, updated) VALUES (?,?,?,?,?,?)",
                (pid, "What the weekly report reads",
                 "Phone: battery level and temperature, charge cycles, storage free, Android version and security "
                 "patch, time since the last restart, and (with Usage access) screen time and the most used apps. "
                 "You: daily totals of steps, sleep, resting heart rate and workouts from Health Connect, once "
                 "allowed in the Loyd app; weight, mood and water when you tell Loyd. Daily totals only, kept in this "
                 "Loyd's own memory and nowhere else. Read-only and shared copies can't see them. Ask Loyd to "
                 "forget my numbers to wipe them. Not medical advice.", "seed", now, now))
    for title, text in (
            ("Install the Loyd app on your phone",
             "It sends the phone's numbers with each sync. Open Phone in the app and allow the calendar too if you like."),
            ("Allow health data in the Loyd app",
             "In the Loyd app: Phone and health, then Allow health data. On Android 14 and later the phone counts "
             "steps by itself. Sleep and heart rate need a watch or app (Fitbit, Pixel Watch, Samsung Health) "
             "connected to Health Connect."),
            ("Turn on screen time",
             "In the Loyd app: Phone and health, then Screen time, and follow its steps. On Android 13 and later an "
             "app installed from a file needs Allow restricted settings (App info, three dots) before the "
             "Usage access switch works.")):
        con.execute("INSERT INTO tasks (project_id, title, description, created, updated) VALUES (?,?,?,?,?)",
                    (pid, title, text, now, now))
    con.execute("INSERT INTO settings (key, value) VALUES ('myweek_project', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(pid),))
    con.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('myweek_since', ?)",   # no report on a week
                (time.strftime("%Y-%m-%d", time.gmtime(now - 86400)),))                     # from before Loyd


def project_id():
    """My week's id while it is still there and not archived, else None."""
    rows = localbrain._q("SELECT p.id FROM settings s JOIN projects p ON p.id = CAST(s.value AS INTEGER) "
                         "WHERE s.key='myweek_project' AND p.status!='archived'")
    return rows[0]["id"] if rows else None


# ── taking numbers ───────────────────────────────────────────────────────────

def _setting(key, value=None):
    if value is None:
        rows = localbrain._q("SELECT value FROM settings WHERE key=?", (key,))
        return rows[0]["value"] if rows else ""
    localbrain._q("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, str(value)), write=True)


def _num(what, value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    low, high = RANGES[what]
    return v if low <= v <= high and v == v else None


def _day(text):
    try:
        return date.fromisoformat(str(text)[:10]).isoformat()
    except ValueError:
        return None


def _put(rows, how="set"):
    """rows: (day, what, value). how: set (replace), low (keep the smaller), high (keep the larger)."""
    if not rows:
        return
    keep = {"set": "excluded.value", "low": "MIN(value, excluded.value)", "high": "MAX(value, excluded.value)"}[how]
    with localbrain._LOCK:
        con = localbrain._connect()
        try:
            with con:
                con.executemany(f"INSERT INTO day_numbers (day, what, value) VALUES (?,?,?) "
                                f"ON CONFLICT(day, what) DO UPDATE SET value={keep}", rows)
        finally:
            con.close()


def _text(v, most=60):
    return str(v or "").strip()[:most]


def take(body):
    """The phone's part of a sync: its device block and its health block. Bad values are dropped."""
    today = assistant.now().date()
    oldest = today - timedelta(days=40)
    device = body.get("device")
    if isinstance(device, dict):
        d = today.isoformat()
        for what, key, how in (("battery_low", "battery", "low"), ("battery_hot", "temp", "high"),
                               ("free_gb", "free_gb", "set"), ("up_hours", "up_hours", "high")):
            v = _num(what, device.get(key))
            if v is not None:
                _put([(d, what, round(v, 1))], how)
        screen = []
        for row in (device.get("screen") or [])[:40] if isinstance(device.get("screen"), list) else []:
            day, v = _day(row.get("day")) if isinstance(row, dict) else None, None
            if day and oldest.isoformat() <= day <= d:
                v = _num("screen_minutes", row.get("minutes"))
            if v is not None:
                screen.append((day, "screen_minutes", round(v)))
        _put(screen)
        apps = [{"name": _text(a.get("name"), 40)}
                for a in (device.get("apps") or [])[:5] if isinstance(a, dict) and _text(a.get("name"))]
        cycles = _num("up_hours", device.get("cycles"))                 # any sane whole number
        facts = {"model": _text(device.get("model")), "android": _text(device.get("android"), 10),
                 "patch": _day(device.get("patch")) or "", "health": _text(device.get("health"), 20),
                 "cycles": int(cycles) if cycles is not None and cycles > 0 else None,
                 "total_gb": _num("free_gb", device.get("total_gb")), "usage": bool(device.get("usage")),
                 "apps": apps, "seen": time.time()}
        _setting("phone_device", json.dumps(facts))
    health = body.get("health")
    if isinstance(health, dict):
        state = health.get("status") if health.get("status") in HEALTH_STATES else "not_allowed"
        allowed = [a for a in (health.get("allowed") or []) if a in HEALTH] if isinstance(health.get("allowed"), list) else []
        _setting("phone_health", json.dumps({"status": state, "allowed": allowed, "seen": time.time()}))
        rows = []
        for row in (health.get("days") or [])[:40] if isinstance(health.get("days"), list) else []:
            day = _day(row.get("day")) if isinstance(row, dict) else None
            if not day or not oldest.isoformat() <= day <= today.isoformat():
                continue
            for what in HEALTH:
                v = _num(what, row.get(what))
                if v is not None:
                    rows.append((day, what, round(v)))
        _put(rows)
    if isinstance(body.get("knows"), list):
        _setting("phone_knows", ",".join(str(k)[:20] for k in body["knows"][:10]))
    localbrain._q("DELETE FROM day_numbers WHERE day<?", ((today - timedelta(days=KEEP_DAYS)).isoformat(),),
                  write=True)


def log_day(what, value, day="", unit=""):
    """Something the owner told Loyd about their day: weight, mood or water."""
    what = str(what or "").strip().lower()
    if what not in LOGGABLE:
        raise ValueError("log_day takes weight, mood or water")
    v = _num(what, value)
    if v is None:
        raise ValueError(f"{what} is {LOGGABLE[what]}")
    d = _day(day) if day else assistant.now().date().isoformat()
    if not d:
        raise ValueError("day looks like 2027-01-05")
    if what == "weight" and str(unit).strip().lower() in ("kg", "lb", "lbs"):
        _setting("weight_unit", "lb" if str(unit).strip().lower().startswith("lb") else "kg")
    _put([(d, what, round(v, 1))])
    return {"logged": what, "day": d, "value": round(v, 1)}


def forget_my_numbers():
    """Wipes every number and report this file holds about the phone and its owner."""
    with localbrain._LOCK:
        con = localbrain._connect()
        try:
            with con:
                gone = con.execute("DELETE FROM day_numbers").rowcount
                reports = con.execute("DELETE FROM week_reports").rowcount
                con.execute("DELETE FROM settings WHERE key IN ('phone_device','phone_health','weight_unit')")
        finally:
            con.close()
    return {"forgot_days": gone, "forgot_reports": reports}


# ── the report ───────────────────────────────────────────────────────────────

def week_of(day):
    """The Monday of the week holding day."""
    return day - timedelta(days=day.weekday())


def _numbers(start, days=7):
    rows = localbrain._q("SELECT day, what, value FROM day_numbers WHERE day>=? AND day<?",
                         (start.isoformat(), (start + timedelta(days=days)).isoformat()))
    out = {}
    for r in rows:
        out.setdefault(r["what"], {})[r["day"]] = r["value"]
    return out


def _date(d):
    return f"{d:%a} {d.day} {d:%b}"            # Mon 4 Jan, on every system (%-d is not on Windows)


def _avg(values):
    values = list(values)
    return sum(values) / len(values) if values else None


def _hm(minutes):
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


def _change(now, before, unit_fmt, more_is="", close=0.03):
    """' up 12% on last week' / ' about the same as last week' / ''."""
    if now is None or not before:
        return ""
    ratio = (now - before) / before
    if abs(ratio) < close:
        return ", about the same as the week before"
    word = "up" if ratio > 0 else "down"
    return f", {word} {unit_fmt(abs(now - before))} on the week before"


def _facts():
    try:
        return json.loads(_setting("phone_device") or "{}")
    except ValueError:
        return {}


def _health_state():
    try:
        return json.loads(_setting("phone_health") or "{}")
    except ValueError:
        return {}


def build(monday):
    """The report for the week starting monday: {"text", "numbers", "headline"}. Reads only."""
    this, before = _numbers(monday), _numbers(monday - timedelta(days=7))
    end = monday + timedelta(days=6)
    you, phone, tips, miss = [], [], [], []
    nums = {}

    steps = this.get("steps", {})
    if steps:
        a, b = _avg(steps.values()), _avg(before.get("steps", {}).values())
        best = max(steps, key=steps.get)
        nums["steps_a_day"] = round(a)
        you.append(f"Steps: {round(a):,} a day over {len(steps)} day(s)"
                   + _change(a, b, lambda d: f"{round(d):,} a day")
                   + f". Best day {date.fromisoformat(best):%A} ({round(steps[best]):,}).")
        if a < 5000:
            tips.append("A ten minute walk after a meal adds about a thousand steps. Ask Loyd to make it a habit.")
    sleep = this.get("sleep_minutes", {})
    if sleep:
        a, b = _avg(sleep.values()), _avg(before.get("sleep_minutes", {}).values())
        nums["sleep_a_night"] = round(a)
        you.append(f"Sleep: {_hm(a)} a night over {len(sleep)} night(s)" + _change(a, b, _hm) + ".")
        if a < 7 * 60:
            tips.append("Most grown-ups do best on seven hours or more. A bedtime reminder 20 minutes earlier "
                        "is an easy first step: ask Loyd to set one.")
    hr = this.get("resting_hr", {})
    if hr:
        a, b = _avg(hr.values()), _avg(before.get("resting_hr", {}).values())
        nums["resting_hr"] = round(a)
        you.append(f"Resting heart rate: {round(a)} on average" + _change(a, b, lambda d: f"{round(d)}") + ".")
    ex = this.get("exercise_minutes", {})
    if ex:
        total = sum(ex.values())
        nums["exercise_minutes"] = round(total)
        you.append(f"Workouts: {_hm(total)} in all, on {len(ex)} day(s).")
    weight = this.get("weight", {})
    if weight:
        unit = _setting("weight_unit") or ""
        last = weight[max(weight)]
        earlier = before.get("weight", {})
        moved = f", {last - earlier[max(earlier)]:+.1f} on the week before" if earlier else ""
        you.append(f"Weight: {last:g}{' ' + unit if unit else ''} on your last log{moved}.")
    mood = this.get("mood", {})
    if mood:
        you.append(f"Mood: {_avg(mood.values()):.1f} out of 5 on average, over {len(mood)} day(s).")
    water = this.get("water", {})
    if water:
        you.append(f"Water: {_avg(water.values()):.1f} glasses a day on the days you logged it.")

    state = _health_state()
    if not any(this.get(k) for k in HEALTH):
        if state.get("status") == "old_android":
            miss.append("Health numbers need Android 14 or later on the phone.")
        elif state.get("status") == "no_health_connect":
            miss.append("This phone has no Health Connect, so there are no health numbers yet.")
        elif state:
            miss.append("No health numbers yet: in the Loyd app, open Phone and health and allow health data.")
        else:
            miss.append("No health numbers yet: install the Loyd app on your phone, then allow health data in it.")

    facts = _facts()
    screen = this.get("screen_minutes", {})
    if screen:
        a, b = _avg(screen.values()), _avg(before.get("screen_minutes", {}).values())
        nums["screen_a_day"] = round(a)
        line = f"Screen time: {_hm(a)} a day" + _change(a, b, _hm) + "."
        apps = [x["name"] for x in facts.get("apps") or [] if x.get("name")][:3]
        if apps:
            line += " Most used: " + ", ".join(apps) + "."
        phone.append(line)
    elif facts and not facts.get("usage"):
        miss.append("No screen time yet: in the Loyd app, Phone and health, then Screen time.")
    low = this.get("battery_low", {})
    if low:
        flat = sorted(d for d, v in low.items() if v <= 15)
        nums["battery_low_days"] = len(flat)
        line = f"Battery: lowest {round(min(low.values()))}%"
        line += f", under 15% on {len(flat)} day(s)." if flat else ", never under 15%."
        if facts.get("cycles"):
            line += f" {facts['cycles']:,} charge cycles so far."
        if facts.get("health") and facts["health"] != "good":
            line += f" Android rates the battery's health as {facts['health']}."
        phone.append(line)
        if len(flat) >= 3:
            tips.append("The battery ran under 15% on several days. Charging a little earlier is kinder to it "
                        "than running it flat.")
    hot = this.get("battery_hot", {})
    if hot and max(hot.values()) >= 42:
        phone.append(f"It ran hot: the battery reached {round(max(hot.values()))}°C.")
        tips.append("The phone ran hot. Out of the sun and off the charger while gaming helps it last.")
    free = this.get("free_gb", {})
    if free:
        last = free[max(free)]
        total = facts.get("total_gb")
        share = f" ({100 * last / total:.0f}% of {total:.0f} GB)" if total else ""
        phone.append(f"Storage: {last:.1f} GB free{share}.")
        if (total and last / total < 0.1) or last < 3:
            tips.append("Storage is nearly full. Old videos and the Downloads folder are usually the quickest wins.")
    if facts.get("patch"):
        age = (end - date.fromisoformat(facts["patch"])).days
        line = f"Security update from {facts['patch']}"
        line += f" on Android {facts['android']}." if facts.get("android") else "."
        if age > 75:
            line += " That is over two months old."
            tips.append("Check for a system update: Settings, System, Software updates.")
        phone.append(line)
    up = this.get("up_hours", {})
    if up and max(up.values()) >= 14 * 24:
        phone.append(f"Last restart about {round(max(up.values()) / 24)} days ago.")
        tips.append("A restart every week or two clears out a lot of small slowdowns.")
    if not facts:
        miss.append("No phone numbers yet: the Loyd app sends them with each sync.")

    head = f"Your week, {_date(monday)} to {_date(end)}"
    parts = [head]
    if you:
        parts.append("You\n" + "\n".join("- " + x for x in you))
    if phone:
        parts.append("Your phone\n" + "\n".join("- " + x for x in phone))
    if tips:
        parts.append("Worth trying\n" + "\n".join("- " + x for x in tips[:2]))
    if miss:
        parts.append("Not there yet\n" + "\n".join("- " + x for x in miss))
    if not you and not phone:
        parts.insert(1, "Nothing to report for this week yet.")
    parts.append("This is a summary of your own numbers, not medical advice.")
    headline = (you + phone + ["Nothing to report yet."])[0]
    return {"text": "\n\n".join(parts), "numbers": nums, "headline": headline, "week": monday.isoformat()}


def due(now=None):
    """The Monday of the week whose report is due and not written yet, else None."""
    now = now or assistant.now()
    monday = week_of(now.date())
    if now.weekday() == 0 and (now.hour, now.minute) < REPORT_AT:
        monday -= timedelta(days=7)                 # Monday before 08:00: last week's is not due yet
    last = monday - timedelta(days=7)
    if (last + timedelta(days=6)).isoformat() < (_setting("myweek_since") or ""):
        return None
    if localbrain._q("SELECT 1 FROM week_reports WHERE week=?", (last.isoformat(),)):
        return None
    return last


def tick(now=None):
    """Write last week's report if it is due. Safe to call often, from anywhere. Returns it or None."""
    week = due(now)
    if week is None:
        return None
    rep = build(week)
    if not localbrain._q("SELECT 1 FROM day_numbers WHERE day>=? AND day<?",
                         ((week - timedelta(days=7)).isoformat(), (week + timedelta(days=7)).isoformat())):
        if localbrain._q("SELECT 1 FROM week_reports LIMIT 1") or not project_id():
            return None                              # nothing at all to say: no report, no ring
    rep["text"] = _with_week_ahead(rep["text"])
    with localbrain._LOCK:
        con = localbrain._connect()
        try:
            with con:
                made = con.execute("INSERT OR IGNORE INTO week_reports (week, text, numbers, created) VALUES (?,?,?,?)",
                                   (rep["week"], rep["text"], json.dumps(rep["numbers"]), time.time())).rowcount
        finally:
            con.close()
    if not made:                                     # another program wrote it first
        return None
    pid = project_id()
    if pid:
        localbrain.create_project_note(pid, f"Your report for the week of {_date(week)} is ready. Ask Loyd "
                                            "\"how was my week\" to read it.", author="Loyd")
    return rep


def _with_week_ahead(text):
    """The written report gets the coming week's weather before its last line, when places are saved."""
    try:
        import weather
        ahead = weather.week_ahead()
    except Exception:                                # noqa: BLE001 - the weather never stops a report
        ahead = ""
    if not ahead:
        return text
    head, _, last = text.rpartition("\n\n")
    return f"{head}\n\n{ahead}\n\n{last}"


def ring():
    """The newest report for the phone to ring, while it is fresh, for an app that knows reports."""
    if "report" not in (_setting("phone_knows") or "").split(","):
        return None
    rows = localbrain._q("SELECT * FROM week_reports ORDER BY week DESC LIMIT 1")
    if not rows or time.time() - (rows[0]["created"] or 0) > RING_HOURS * 3600:
        return None
    r = rows[0]
    at = max(datetime(1970, 1, 1) + timedelta(seconds=r["created"]) + _offset(), assistant.now())
    head = r["text"].split("\n\n")
    return {"key": f"w{r['week']}", "id": 0, "day": at.date().isoformat(), "at": at.strftime(assistant.WHEN),
            "text": head[0], "body": "\n\n".join(head[1:3])[:1500], "kind": "report", "streak": 0}


def _offset():
    rows = localbrain._q("SELECT value FROM settings WHERE key='utc_offset'")
    return timedelta(minutes=int(rows[0]["value"])) if rows else timedelta()


def my_week(week=""):
    """A written report, or this week so far."""
    tick()
    if str(week).strip().lower() in ("", "last", "latest"):
        rows = localbrain._q("SELECT * FROM week_reports ORDER BY week DESC LIMIT 1")
        if rows:
            return {"week": rows[0]["week"], "report": rows[0]["text"]}
        week = "this"
    if str(week).strip().lower() in ("this", "now", "so far"):
        rep = build(week_of(assistant.now().date()))
        return {"week": rep["week"], "so_far": True, "report": rep["text"]}
    day = _day(week)
    if not day:
        raise ValueError("week is last, this, or a day in it like 2027-01-04")
    monday = week_of(date.fromisoformat(day))
    rows = localbrain._q("SELECT * FROM week_reports WHERE week=?", (monday.isoformat(),))
    return {"week": monday.isoformat(), "report": rows[0]["text"] if rows else build(monday)["text"]}


# ── the My week page in the window ───────────────────────────────────────────

SHOWN = ("steps", "sleep_minutes", "screen_minutes", "exercise_minutes", "resting_hr", "battery_low",
         "mood", "water", "weight")
ALLOWED_NAMES = {"steps": "steps", "sleep_minutes": "sleep", "resting_hr": "resting heart rate",
                 "exercise_minutes": "workouts"}


def _unlock(facts, state, last, nxt):
    """What still stands between this Loyd and a full report, in the order a person does it."""
    out = []
    model = facts.get("model") or "your phone"
    out.append({"key": "phone", "done": bool(facts), "seen": facts.get("seen"),
                "text": f"Phone connected: {model}" if facts else
                "Install the Loyd app on your phone and open it once. It sends the phone's numbers with each sync."})
    status, allowed = state.get("status"), [a for a in state.get("allowed") or [] if a in ALLOWED_NAMES]
    if status == "ok" and allowed:
        text = "Health data allowed: " + ", ".join(ALLOWED_NAMES[a] for a in allowed) + "."
        if not {"sleep_minutes", "resting_hr"} & set(allowed):
            text += " Sleep and heart rate need a watch or app connected to Health Connect."
        out.append({"key": "health", "done": True, "text": text})
    elif status == "old_android":
        out.append({"key": "health", "done": False, "never": True, "text": "Health numbers need Android 14 or later."})
    elif status == "no_health_connect":
        out.append({"key": "health", "done": False, "never": True, "text": "This phone has no Health Connect."})
    else:
        out.append({"key": "health", "done": False, "text": "In the Loyd app: Phone and health, then Allow health data."
                    if facts else "Health data: after the phone is connected, allow it in the Loyd app."})
    if facts.get("usage"):
        out.append({"key": "screen", "done": True, "text": "Screen time is on."})
    else:
        out.append({"key": "screen", "done": False, "text":
                    "In the Loyd app: Phone and health, then Screen time. If the switch is greyed out: App info, the "
                    "three dots, Allow restricted settings, then try the switch again." if facts else
                    "Screen time: after the phone is connected, switch it on in the Loyd app."})
    out.append({"key": "report", "done": bool(last),
                "text": f"Report for the week of {_date(date.fromisoformat(last['week']))} is written." if last else
                f"First report on {nxt}."})
    return out


def glance(now=None):
    """What the My week page shows, with no model: this week day by day, what is still locked,
    the newest report and when the next one comes. Owner only (the window checks)."""
    tick(now)
    now = now or assistant.now()
    monday = week_of(now.date())
    upcoming = monday + timedelta(days=7)
    if now.weekday() == 0 and (now.hour, now.minute) < REPORT_AT:
        upcoming = monday                               # last week's is written at 08:00 today
    nxt = f"{_date(upcoming)} at {REPORT_AT[0]}:{REPORT_AT[1]:02d}"
    nums = _numbers(monday)
    days = [{"day": d, **{w: nums[w][d] for w in SHOWN if d in nums.get(w, {})}}
            for d in ((monday + timedelta(days=i)).isoformat() for i in range(7))]
    rows = localbrain._q("SELECT week, text, created FROM week_reports ORDER BY week DESC LIMIT 1")
    last = dict(rows[0]) if rows else None
    facts, state = _facts(), _health_state()
    rep = build(monday)
    return {"project_id": project_id(), "week": monday.isoformat(), "today": now.date().isoformat(),
            "from": _date(monday), "to": _date(monday + timedelta(days=6)), "next_report": nxt,
            "days": days, "numbers": rep["numbers"], "so_far": rep["text"], "last": last,
            "unit": _setting("weight_unit") or "", "unlock": _unlock(facts, state, last, nxt),
            "apps": [a["name"] for a in facts.get("apps") or [] if a.get("name")][:3]}
