"""My week: the weekly phone and health report. No model, no network, no phone: the phone's
side is the JSON the Loyd app sends with a sync."""
import importlib
import json
from datetime import date, datetime, timedelta

import pytest

CLOCK = {"now": datetime(2027, 1, 5, 12, 0)}          # a Tuesday


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.delenv("LOYD_BRAIN_SEED", raising=False)
    monkeypatch.delenv("LOYD_HOSTED", raising=False)
    import localbrain
    importlib.reload(localbrain)
    import assistant
    import myweek
    CLOCK["now"] = datetime(2027, 1, 5, 12, 0)
    monkeypatch.setattr(assistant, "now", lambda: CLOCK["now"])
    localbrain.list_projects()                         # make + seed the file
    return myweek


def days(start, n, **values):
    return [{"day": (start + timedelta(days=i)).isoformat(), **values} for i in range(n)]


def device(**over):
    d = {"battery": 54, "charging": False, "temp": 31.5, "health": "good", "cycles": 412, "free_gb": 40.2,
         "total_gb": 128, "android": "16", "patch": "2026-12-05", "model": "Pixel 8", "up_hours": 30,
         "usage": True, "screen": [], "apps": [{"name": "Chrome"}, {"name": "Maps"}]}
    d.update(over)
    return d


def test_every_new_loyd_has_my_week_with_its_unlock_tasks(w):
    import localbrain
    names = [p["name"] for p in localbrain.list_projects()["projects"]]
    assert names == ["Getting started", "My week"]
    pid = w.project_id()
    got = localbrain.get_project(pid)
    assert [t["title"] for t in got["tasks"]][:2] == ["Install the Loyd app on your phone", "Allow health data in the Loyd app"]
    brief = localbrain.project_brief(pid, expand="What the weekly report reads")
    assert "not medical advice" in json.dumps(brief).lower()


def test_empty_seed_means_no_my_week(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "b.db"))
    monkeypatch.setenv("LOYD_BRAIN_SEED", "off")
    import localbrain
    importlib.reload(localbrain)
    assert localbrain.list_projects()["projects"] == []


def test_the_phone_sends_numbers_and_bad_ones_are_dropped(w):
    import localbrain
    w.take({"device": device(battery=12, temp=44, screen=[{"day": "2027-01-04", "minutes": 200},
                                                           {"day": "2027-01-05", "minutes": 99999},
                                                           {"day": "1999-01-01", "minutes": 10}, "junk"]),
            "health": {"status": "ok", "allowed": ["steps", "hacking"],
                       "days": [{"day": "2027-01-04", "steps": 8000, "sleep_minutes": 400, "resting_hr": 5},
                                {"day": "2027-02-01", "steps": 10}, {"day": "nope"}]}})
    w.take({"device": device(battery=60, temp=30)})          # later the same day: lowest and hottest kept
    got = {(r["day"], r["what"]): r["value"] for r in localbrain._q("SELECT * FROM day_numbers")}
    assert got == {("2027-01-05", "battery_low"): 12, ("2027-01-05", "battery_hot"): 44,
                   ("2027-01-05", "free_gb"): 40.2, ("2027-01-05", "up_hours"): 30,
                   ("2027-01-04", "screen_minutes"): 200, ("2027-01-04", "steps"): 8000,
                   ("2027-01-04", "sleep_minutes"): 400}       # resting_hr 5 and the future day dropped
    assert json.loads(w._setting("phone_health"))["allowed"] == ["steps"]
    assert json.loads(w._setting("phone_device"))["cycles"] == 412


def test_the_report_compares_with_the_week_before_and_gives_two_tips_at_most(w):
    mon = date(2027, 1, 4)
    prev = mon - timedelta(days=7)
    w.take({"health": {"status": "ok", "days": days(prev, 7, steps=4000, sleep_minutes=420)}})
    CLOCK["now"] = datetime(2027, 1, 10, 20, 0)
    w.take({"device": device(battery=10, free_gb=2.0, patch="2026-09-01", up_hours=400,
                             screen=days(mon, 7, minutes=240)),
            "health": {"status": "ok", "days": days(mon, 7, steps=4400, sleep_minutes=360, resting_hr=62)}})
    for d in ("2027-01-08", "2027-01-09"):
        w._put([(d, "battery_low", 9)])
    rep = w.build(mon)
    text = rep["text"]
    assert text.startswith("Your week, Mon 4 Jan to Sun 10 Jan")
    assert "Steps: 4,400 a day over 7 day(s), up 400 a day on the week before" in text
    assert "Sleep: 6 h 00 a night over 7 night(s), down 1 h 00 on the week before" in text
    assert "Resting heart rate: 62" in text and "Screen time: 4 h 00 a day. Most used: Chrome, Maps." in text
    assert "under 15% on 3 day(s)" in text and "412 charge cycles" in text
    assert "Storage: 2.0 GB free (2% of 128 GB)" in text and "over two months old" in text
    assert "Last restart about 17 days ago" in text
    tips = text.split("Worth trying\n")[1].split("\n\n")[0].splitlines()
    assert len(tips) == 2 and "walk" in tips[0] and "seven hours" in tips[1]
    assert text.endswith("not medical advice.")
    assert rep["numbers"]["steps_a_day"] == 4400


def test_with_nothing_yet_it_says_what_unlocks_it(w):
    text = w.build(date(2027, 1, 4))["text"]
    assert "Nothing to report" in text and "install the Loyd app" in text
    w.take({"device": device(usage=False), "health": {"status": "not_allowed"}})
    text = w.build(date(2027, 1, 4))["text"]
    assert "allow health data" in text and "Screen time" in text and "install the Loyd app" not in text
    w.take({"health": {"status": "old_android"}})
    assert "Android 14 or later" in w.build(date(2027, 1, 4))["text"]


def test_monday_morning_writes_last_week_once_with_a_note(w):
    import localbrain
    w._setting("myweek_since", "2027-01-04")
    w.take({"health": {"status": "ok", "days": days(date(2027, 1, 4), 3, steps=6000)}})
    CLOCK["now"] = datetime(2027, 1, 11, 7, 59)
    assert w.tick() is None                                  # not 08:00 yet
    CLOCK["now"] = datetime(2027, 1, 11, 8, 0)
    rep = w.tick()
    assert rep["week"] == "2027-01-04" and "6,000 a day" in rep["text"]
    assert w.tick() is None                                  # once
    notes = localbrain.project_brief(w.project_id())["recent_notes"]
    assert len(notes) == 1 and "how was my week" in notes[0]["text"]
    assert "6,000" not in notes[0]["text"]                   # the note carries no numbers
    assert w.my_week()["report"] == rep["text"]


def test_no_report_for_a_week_from_before_loyd(w):
    CLOCK["now"] = datetime(2027, 1, 11, 9, 0)
    w._setting("myweek_since", "2027-01-11")                 # Loyd started after that week
    assert w.tick() is None
    w._setting("myweek_since", "2027-01-08")                 # started during it: it gets a report
    assert w.tick()["week"] == "2027-01-04"


def test_an_empty_week_nudges_once_then_stays_quiet(w):
    CLOCK["now"] = datetime(2027, 1, 11, 9, 0)
    first = w.tick()
    assert first and "install the Loyd app" in first["text"]
    CLOCK["now"] = datetime(2027, 1, 18, 9, 0)
    assert w.tick() is None


def test_only_an_app_that_knows_reports_gets_it_rung(w):
    import reminders
    w.take({"health": {"status": "ok", "days": days(date(2027, 1, 4), 2, steps=7000)}})
    CLOCK["now"] = datetime(2027, 1, 11, 8, 30)
    old = reminders.sync({"ahead": 0, "actions": []})        # Loyd 0.5 doesn't know reports
    assert not [r for r in old["rings"] if r["kind"] == "report"]
    new = reminders.sync({"ahead": 0, "actions": [], "knows": ["report"], "device": device()})
    (ring,) = [r for r in new["rings"] if r["kind"] == "report"]
    assert ring["key"] == "w2027-01-04" and ring["text"].startswith("Your week") and "7,000" in ring["body"]


def test_read_only_callers_never_see_the_numbers(w):
    import localbrain
    for name in ("my_week", "log_day", "forget_my_numbers"):
        assert localbrain.call(name, {"what": "mood", "value": 3}, readonly=True).startswith("DENIED")
    assert "report" in json.loads(localbrain.call("my_week", {}))


def test_log_day_and_forget(w):
    assert w.log_day("weight", 81.4, unit="kg")["value"] == 81.4
    w.log_day("mood", 4)
    with pytest.raises(ValueError):
        w.log_day("mood", 9)
    with pytest.raises(ValueError):
        w.log_day("shoe size", 9)
    text = w.my_week("this")["report"]
    assert "Weight: 81.4 kg" in text and "Mood: 4.0 out of 5" in text
    gone = w.forget_my_numbers()
    assert gone["forgot_days"] == 2 and "Weight" not in w.my_week("this")["report"]


def test_forget_asks_the_operator_first(tmp_path):
    import os
    import subprocess
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "LOYD_BRAIN_DB": str(tmp_path / "t.db")}
    env.pop("LOYD_BRAIN_CMD", None)
    out = subprocess.run([sys.executable, "-c", "import tools; print(tools.needs_confirm('forget_my_numbers', {}),"
                          " tools.needs_confirm('my_week', {}))"], cwd=root, env=env, capture_output=True, text=True)
    assert out.stdout.split() == ["True", "False"], out.stderr[-500:]


def test_the_my_week_page_shows_each_day_and_what_is_still_locked(w):
    w._setting("myweek_since", "2027-01-04")                 # a Loyd started this week: no empty nudge
    g = w.glance()                                            # Tuesday 5 Jan, nothing from a phone yet
    assert g["project_id"] == w.project_id() and g["week"] == "2027-01-04" and g["today"] == "2027-01-05"
    assert [d["day"] for d in g["days"]] == [f"2027-01-{n:02d}" for n in range(4, 11)]
    assert g["days"][0] == {"day": "2027-01-04"} and g["last"] is None
    assert g["next_report"] == "Mon 11 Jan at 8:00"
    assert [(u["key"], u["done"]) for u in g["unlock"]] == [("phone", False), ("health", False), ("screen", False),
                                                           ("report", False)]
    assert "Install the Loyd app" in g["unlock"][0]["text"] and "Mon 11 Jan" in g["unlock"][3]["text"]

    w.take({"device": device(usage=False, screen=[{"day": "2027-01-04", "minutes": 95}]),
            "health": {"status": "ok", "allowed": ["steps"], "days": days(date(2027, 1, 4), 2, steps=4200)}})
    w.log_day("mood", 4)
    g = w.glance()
    assert g["days"][0] == {"day": "2027-01-04", "steps": 4200, "screen_minutes": 95}
    assert g["days"][1] == {"day": "2027-01-05", "steps": 4200, "mood": 4, "battery_low": 54}
    assert g["numbers"]["steps_a_day"] == 4200 and g["apps"] == ["Chrome", "Maps"]
    phone, health, screen, _ = g["unlock"]
    assert phone["done"] and "Pixel 8" in phone["text"] and phone["seen"]
    assert health["done"] and "steps" in health["text"] and "need a watch" in health["text"]
    assert not screen["done"] and "Allow restricted settings" in screen["text"]
    w.take({"health": {"status": "old_android"}})
    assert w.glance()["unlock"][1]["never"] is True


def test_the_my_week_page_carries_the_newest_report(w):
    w._setting("myweek_since", "2027-01-04")
    w.take({"health": {"status": "ok", "days": days(date(2027, 1, 4), 3, steps=6000)}})
    CLOCK["now"] = datetime(2027, 1, 11, 7, 30)               # Monday, before the report is written
    assert w.glance()["next_report"] == "Mon 11 Jan at 8:00"
    CLOCK["now"] = datetime(2027, 1, 11, 9, 0)
    g = w.glance()                                            # opening the page writes a report that is due
    assert g["last"]["week"] == "2027-01-04" and "6,000 a day" in g["last"]["text"]
    assert g["unlock"][3]["done"] and g["next_report"] == "Mon 18 Jan at 8:00"
    assert g["week"] == "2027-01-11" and not any(len(d) > 1 for d in g["days"])
