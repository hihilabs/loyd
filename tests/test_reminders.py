"""Reminders, habits, alarms and the phone's side. No model, no network."""
import importlib
from datetime import datetime, timedelta

import pytest


@pytest.fixture
def r(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    import localbrain
    importlib.reload(localbrain)
    import assistant
    import reminders
    monkeypatch.setattr(assistant, "now", lambda: datetime(2027, 1, 5, 12, 0))     # a Tuesday
    return reminders


@pytest.mark.parametrize("said, words, when, repeat, kind", [
    ("remind me to stretch at 3pm", "Stretch", "2027-01-05 15:00", "", "reminder"),
    ("Remind me at 3 to call Sam", "Call Sam", "2027-01-05 15:00", "", "reminder"),
    ("remind me to call mum tomorrow at 9", "Call mum", "2027-01-06 09:00", "", "reminder"),
    ("remind me in 20 minutes to move the washing", "Move the washing", "2027-01-05 12:20", "", "reminder"),
    ("remind me to take pills every day at 8pm", "Take pills", "2027-01-05 20:00", "daily", "reminder"),
    ("remind me to put the bins out every thursday at 6pm", "Put the bins out", "2027-01-07 18:00", "weekly", "reminder"),
    ("wake me at 6:30", "Wake up", "2027-01-06 06:30", "", "alarm"),
    ("set an alarm for 7am weekdays", "Alarm", "2027-01-06 07:00", "weekdays", "alarm"),
    ("habit: stretch at 21:00", "Stretch", "2027-01-05 21:00", "daily", "habit"),
])
def test_plain_sentences(r, said, words, when, repeat, kind):
    got = r.parse(said)
    assert (got[0], got[1].strftime(r.WHEN), got[2], got[3]) == (words, when, repeat, kind)


@pytest.mark.parametrize("said", ["remind me to call Sam", "what did I ask you to remind me about at 3pm",
                                  "can we connect to calendar", "remind me at 25:00 to x",
                                  "remind me today at 9am to x", "buy 2 eggs"])
def test_unsure_goes_to_the_model(r, said):
    assert r.parse(said) is None


def test_quick_says_what_it_set(r):
    assert r.quick("remind me to stretch at 3pm") == "Reminder 1: “Stretch”, Tuesday 15:00."
    assert r.list_reminders()["reminders"][0]["next"] == "2027-01-05 15:00"


def test_habit_streak_and_rings(r):
    hid = r.set_reminder("Stretch", "2027-01-03 21:00", kind="habit")["set"]
    r.done_reminder(hid, "2027-01-03")
    r.done_reminder(hid, "2027-01-04")
    assert r.streak(r._get(hid)) == 2                       # today still open
    assert r.done_reminder(hid)["streak"] == 3
    days = [x["day"] for x in r.rings()]
    assert "2027-01-05" not in days and days[0] == "2027-01-06" and len(days) == 6


def test_one_off_done_and_snooze(r):
    rid = r.set_reminder("Call", "2027-01-05 13:00")["set"]
    r.snooze_reminder(rid, "2027-01-05 14:00")
    assert [x["at"] for x in r.rings()] == ["2027-01-05 13:00", "2027-01-05 14:00"]
    r.done_reminder(rid)
    assert r.rings() == []
    with pytest.raises(ValueError):
        r.set_reminder("late", "2027-01-05 09:00")


def test_phone_calendar_reaches_the_agenda(r):
    import assistant
    assert "not connected" in assistant.calendar_agenda(1)["phone"]
    assistant.add_event("Dentist", "2027-01-05 15:00")
    back = r.sync({"ahead": -480, "next_alarm": "2027-01-06 06:00", "events": [
        {"title": "Standup", "starts": "2027-01-05 13:00", "minutes": 15, "calendar": "Work"},
        {"title": "Trip", "starts": "2027-01-04 00:00", "minutes": 2880, "all_day": True}, {"starts": "junk"}]})
    assert [e["title"] for e in assistant.calendar_agenda(1)["events"]] == ["Trip", "Standup", "Dentist"]
    assert assistant.what_next()["next_event"]["title"] == "Standup"
    assert assistant.what_next()["next_alarm"] == "2027-01-06 06:00"
    assert [(x["kind"], x["at"]) for x in back["rings"]] == [("event", "2027-01-05 14:50")]
    assert back["events"][0]["title"] == "Dentist"
    r.sync({"calendar": False})
    assert [e["title"] for e in assistant.calendar_agenda(1)["events"]] == ["Dentist"]


def test_stale_taps_from_the_phone_are_ignored(r):
    assert r.sync({"actions": [{"what": "done", "id": 99}, "junk", {"what": "snooze", "id": "x"}]})["rings"] == []


def test_the_window_takes_a_reminder_without_the_model(r, monkeypatch):
    import gui
    said = []
    chat = gui.Chat({"user": "me", "operator": True}, said.append)
    monkeypatch.setattr(gui, "LoydAgent", lambda **kw: pytest.fail("no model for a plain reminder"))
    chat.run(gui.Local(), None, "remind me to stretch at 3pm", [])
    chat.close()
    assert said == [{"kind": "answer", "text": "Reminder 1: “Stretch”, Tuesday 15:00."}]


def test_the_widget_gets_today(r):
    import assistant
    hid = r.set_reminder("Stretch", "2027-01-05 21:00", kind="habit")["set"]
    r.set_reminder("Call", "2027-01-05 13:00")
    assistant.add_event("Dentist", "2027-01-05 15:00")
    r.done_reminder(hid)
    t = r.sync({})["today"]
    assert t["event"]["title"] == "Dentist" and t["reminder"]["text"] == "Call"
    assert t["habits"] == [{"id": hid, "text": "Stretch", "streak": 1, "done": True, "day": "2027-01-05"}]
