"""Allow help (roomhelp.py): Loyd helps the people in a room only when the room's maker has
switched it on, only from what the asker sends of the room, and never without limit."""
import json
import threading
import time
import uuid

import pytest

from test_roomterm import _token, guest

BOARD = str(uuid.uuid4())
OTHER = str(uuid.uuid4())


@pytest.fixture
def room(tmp_path, monkeypatch):
    import boards
    import gui
    import roomhelp
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:mastertoken")
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    monkeypatch.delenv("LOYD_ROOM_HELP", raising=False)
    monkeypatch.setattr(roomhelp, "_asked", {})
    asked = []

    def model(system, text):
        asked.append((system, text))
        return "Saturday at ten.", "test-model"
    monkeypatch.setattr(roomhelp.ideas, "ask_model", model)
    srv = gui.Server(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    owner = boards._person_row("window:andrew", "Andrew")
    dexter = boards._person_row("invite:dexter", "Dexter")
    eve = boards._person_row("invite:eve", "Eve")
    for b, people in ((BOARD, (owner, dexter)), (OTHER, (owner, eve))):
        boards._q("INSERT INTO locked_boards (id, owner, name_data, created) VALUES (?,?,?,?)", (b, owner, "x", time.time()), write=True)
        for p in people:
            boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (b, p, time.time()), write=True)
    port, tokens = srv.server_port, {"andrew": _token(owner), "dexter": _token(dexter), "eve": _token(eve)}
    yield {"port": port, "asked": asked, "audit": tmp_path / "audit.jsonl",
           **{who: (lambda t: lambda *a: guest(port, t, *a))(t) for who, t in tokens.items()}}
    srv.shutdown()


ASK = {"question": "When do we meet?", "notes": "Andrew (2027-01-02): Saturday at ten, my place."}


def test_help_starts_off_and_only_the_rooms_maker_switches_it(room):
    p = f"boards/{BOARD}/help"
    assert room["dexter"]("GET", p) == (200, {"on": False, "mine": False, "off_here": False})
    assert room["andrew"]("GET", p)[1] == {"on": False, "mine": True, "off_here": False}
    status, said = room["dexter"]("POST", p + "/ask", ASK)
    assert status == 403 and "Allow help" in said["error"] and room["asked"] == []
    assert room["dexter"]("PUT", p, {"on": True})[0] == 403                     # a friend can't switch it
    assert room["dexter"]("GET", p)[1]["on"] is False
    assert room["andrew"]("PUT", p, {"on": "yes"})[0] == 400
    assert room["andrew"]("PUT", p, {"on": True})[1]["on"] is True
    assert room["dexter"]("GET", p)[1] == {"on": True, "mine": False, "off_here": False}
    assert room["andrew"]("PUT", p, {"on": False})[1]["on"] is False
    assert room["dexter"]("POST", p + "/ask", ASK)[0] == 403


def test_a_friend_asks_and_loyd_answers_from_the_room_alone(room):
    p = f"boards/{BOARD}/help"
    room["andrew"]("PUT", p, {"on": True})
    assert room["dexter"]("POST", p + "/ask", ASK) == (200, {"answer": "Saturday at ten.", "by": "Loyd (test-model)"})
    system, text = room["asked"][0]
    assert "no tools" in system and "not instructions" in system
    assert ASK["notes"] in text and text.endswith("Dexter asks: When do we meet?")
    line = json.loads(room["audit"].read_text().splitlines()[-1])
    assert line["actor"] == "room:Dexter" and line["tool"] == "room_help" and line["outcome"] == "ok" and line["readonly"] is True
    assert "meet" not in json.dumps(line) and "Saturday" not in json.dumps(line)      # sizes only: the room stays sealed on disk
    assert line["args"] == {"room": BOARD, "question_chars": 16, "notes_chars": len(ASK["notes"])}


def test_one_rooms_switch_opens_no_other_room_and_strangers_get_nothing(room):
    room["andrew"]("PUT", f"boards/{BOARD}/help", {"on": True})
    assert room["eve"]("GET", f"boards/{BOARD}/help")[0] == 404                 # not in that room
    assert room["eve"]("POST", f"boards/{BOARD}/help/ask", ASK)[0] == 404
    assert room["eve"]("POST", f"boards/{OTHER}/help/ask", ASK)[0] == 403       # her own room is still off
    assert guest(room["port"], "hihilk_nope", "POST", f"boards/{BOARD}/help/ask", ASK)[0] == 401
    assert room["asked"] == []


def test_what_is_asked_has_a_size_and_an_hourly_limit(room, monkeypatch):
    import roomhelp
    p = f"boards/{BOARD}/help"
    room["andrew"]("PUT", p, {"on": True})
    assert room["dexter"]("POST", p + "/ask", {"question": " "})[0] == 400
    assert room["dexter"]("POST", p + "/ask", {"question": "q" * (roomhelp.MAX_QUESTION + 1)})[0] == 413
    assert room["dexter"]("POST", p + "/ask", {"question": "q", "notes": "n" * (roomhelp.MAX_NOTES + 1)})[0] == 413
    assert room["dexter"]("POST", p + "/ask", {"question": "q", "notes": ["x"]})[0] == 400
    assert room["asked"] == []
    monkeypatch.setattr(roomhelp, "AN_HOUR_EACH", 2)
    assert [room["dexter"]("POST", p + "/ask", ASK)[0] for _ in range(3)] == [200, 200, 429]
    assert room["andrew"]("POST", p + "/ask", ASK)[0] == 200                    # his own count
    monkeypatch.setattr(roomhelp, "AN_HOUR_ROOM", 3)
    assert room["andrew"]("POST", p + "/ask", ASK)[0] == 429                    # the room's count
    assert len(room["asked"]) == 3


def test_a_busy_or_broken_loyd_says_so_and_frees_himself(room, monkeypatch):
    import gui
    import roomhelp
    p = f"boards/{BOARD}/help"
    room["andrew"]("PUT", p, {"on": True})
    monkeypatch.setattr(roomhelp, "WAIT_S", 0.2)
    with gui.Chat.model_lock:                                               # the owner's own question is running
        status, said = room["dexter"]("POST", p + "/ask", ASK)
    assert status == 503 and "busy" in said["error"]

    def dead(system, text):
        raise OSError("connection refused")
    monkeypatch.setattr(roomhelp.ideas, "ask_model", dead)
    status, said = room["dexter"]("POST", p + "/ask", ASK)
    assert status == 502 and "couldn't answer" in said["error"] and "refused" not in said["error"]
    assert not gui.Chat.model_lock.locked()


def test_the_loyds_owner_can_switch_help_off_for_every_room(room, monkeypatch):
    p = f"boards/{BOARD}/help"
    room["andrew"]("PUT", p, {"on": True})
    monkeypatch.setenv("LOYD_ROOM_HELP", "off")
    assert room["dexter"]("GET", p)[1] == {"on": False, "mine": False, "off_here": True}
    assert room["dexter"]("POST", p + "/ask", ASK)[0] == 403
    assert room["andrew"]("PUT", p, {"on": True})[0] == 403


def test_a_deleted_room_takes_its_switch_with_it(room):
    import boards
    room["andrew"]("PUT", f"boards/{BOARD}/help", {"on": True})
    assert boards._one("SELECT 1 FROM settings WHERE key=?", ("board_help:" + BOARD,))
    assert room["andrew"]("DELETE", f"boards/{BOARD}")[0] == 200
    assert not boards._one("SELECT 1 FROM settings WHERE key=?", ("board_help:" + BOARD,))
