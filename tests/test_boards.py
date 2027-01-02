"""Locked boards served by this Loyd (boards.py): who may pair, and the door in the window.
The whole protocol is run by the app's own check (deploy/android/check/Check.java), 25 steps,
against a running gui.py; these cover the parts that are ours alone."""
import json

import pytest

from test_gui import Window, server, owner  # noqa: F401  (fixtures)

import boards


def call(srv, method, path, body=None, headers=None):
    w = Window(srv.server_port)
    w.cookie = ""
    return w.ask(method, "/ideas/api/" + path, body, headers)


def test_a_window_code_pairs_once_and_only_the_operator_gets_one(server, owner):
    st, got = owner.post("/api/boards/code")
    assert st == 200 and len(got["code"]) == 19 and got["tailscale"] is False
    st, paired = call(server, "POST", "pair", {"code": got["code"], "label": "Pixel"})
    assert st == 200 and paired["token"].startswith("hihilk_") and paired["name"] == "andrew"
    assert call(server, "POST", "pair", {"code": got["code"]})[0] == 403          # once only
    viewer = Window(server.server_port)
    viewer.post("/api/login", token="viewtoken")
    assert viewer.post("/api/boards/code")[0] == 403


def test_the_phone_token_is_the_only_way_in(server, owner):
    assert call(server, "GET", "me")[0] == 401
    assert owner.ask("GET", "/ideas/api/me")[0] == 401                          # the window's cookie is not a token
    code = owner.post("/api/boards/code")[1]["code"]
    token = call(server, "POST", "pair", {"code": code})[1]["token"]
    st, me = call(server, "GET", "me", headers={"Authorization": "Bearer " + token})
    assert st == 200 and me["boards"] == [] and me["key"] is None


def test_no_code_needs_tailscale_switched_on(server):
    who = {"Tailscale-User-Login": "andrew@example.com", "Tailscale-User-Name": "Andrew"}
    st, said = call(server, "POST", "pair", {}, who)
    assert st == 403 and "code" in said["error"]


def test_tailscale_lets_the_first_login_in_and_no_one_else(server, monkeypatch):
    monkeypatch.setenv("LOYD_TAILSCALE_SIGNIN", "on")
    assert call(server, "POST", "pair", {})[0] == 403                           # not through tailscale serve
    st, got = call(server, "POST", "pair", {}, {"Tailscale-User-Login": "Andrew@example.com",
                                                "Tailscale-User-Name": "Andrew"})
    assert st == 200 and got["name"] == "Andrew"
    again = call(server, "POST", "pair", {}, {"Tailscale-User-Login": "andrew@example.com"})[1]
    assert again["user"] == got["user"] and again["token"] != got["token"]      # a second phone, same person
    st, said = call(server, "POST", "pair", {}, {"Tailscale-User-Login": "stranger@example.com"})
    assert st == 403 and "Tailscale account" in said["error"]


def test_listed_logins_are_let_in(server, monkeypatch):
    monkeypatch.setenv("LOYD_TAILSCALE_SIGNIN", "on")
    monkeypatch.setenv("LOYD_TAILSCALE_USERS", "andrew@example.com, geoff@example.com")
    a = call(server, "POST", "pair", {}, {"Tailscale-User-Login": "andrew@example.com"})[1]
    g = call(server, "POST", "pair", {}, {"Tailscale-User-Login": "geoff@example.com"})[1]
    assert a["user"] != g["user"]
    assert call(server, "POST", "pair", {}, {"Tailscale-User-Login": "eve@example.com"})[0] == 403
    people = call(server, "GET", "people", headers={"Authorization": "Bearer " + a["token"]})[1]["people"]
    assert [p["name"] for p in people] == ["geoff@example.com"]


def test_bad_requests_are_answered_plainly(server, owner):
    code = owner.post("/api/boards/code")[1]["code"]
    auth = {"Authorization": "Bearer " + call(server, "POST", "pair", {"code": code})[1]["token"]}
    assert call(server, "GET", "nowhere", headers=auth)[0] == 404
    assert call(server, "DELETE", "me", headers=auth)[0] == 405
    assert call(server, "POST", "boards", {"id": "nope"}, auth) == (400, {"error": "id is not an id"})
    st, said = call(server, "POST", "boards", {"id": "6f1c1f7e-8a3e-4b6e-9a3c-1d2e3f4a5b6c",
                                               "name_data": "AAAA"}, auth)
    assert st == 409 and said["error"] == "set up keys first"


def test_the_tables_come_from_the_memory_file_steps():
    import brainfile
    assert "board_items" in brainfile.STEPS[1][0] and boards.MAX_ITEM == 256 * 1024   # step 2


BOARD = "6f1c1f7e-8a3e-4b6e-9a3c-1d2e3f4a5b6c"
INVITE = "0b7e3c52-1f0a-4d7e-9c3b-5a6e7f8091a2"


def _maker(server, owner):
    """A paired person who made a board (written straight in: keys and sealed names are the app's business)."""
    import hashlib
    import time
    code = owner.post("/api/boards/code")[1]["code"]
    got = call(server, "POST", "pair", {"code": code})[1]
    boards._q("INSERT INTO locked_boards (id, owner, name_data, created) VALUES (?,?,?,?)",
              (BOARD, got["user"], "AAAA", time.time()), write=True)
    boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)",
              (BOARD, got["user"], time.time()), write=True)
    auth = "ab" * 32
    return {"Authorization": "Bearer " + got["token"]}, auth, hashlib.sha256(auth.encode()).hexdigest()


def test_a_texted_invite_pairs_one_new_person_once(server, owner):
    maker, auth, digest = _maker(server, owner)
    assert call(server, "POST", f"boards/{BOARD}/invites", {"id": INVITE, "digest": digest}, maker)[0] == 200
    st, said = call(server, "POST", "pair", {"invite": INVITE, "auth": "cd" * 32, "name": "Geoff"})
    assert st == 403 and "wrong" in said["error"]
    assert call(server, "POST", "pair", {"invite": INVITE, "auth": auth, "name": " "})[0] == 400
    st, friend = call(server, "POST", "pair", {"invite": INVITE, "auth": auth, "name": "  Geoff  ", "label": "Pixel"})
    assert st == 200 and friend["name"] == "Geoff" and friend["token"].startswith("hihilk_")
    st, said = call(server, "POST", "pair", {"invite": INVITE, "auth": auth, "name": "Eve"})
    assert st == 403 and "used" in said["error"]
    rows = call(server, "GET", f"boards/{BOARD}/invites", headers=maker)[1]["invites"]
    assert rows[0]["user"] == friend["user"] and rows[0]["proof"] is None
    fa = {"Authorization": "Bearer " + friend["token"]}
    assert call(server, "GET", f"boards/{BOARD}/items", headers=fa)[0] == 404        # not let in by pairing alone
    assert call(server, "GET", f"boards/{BOARD}/invites", headers=fa)[0] == 404
    assert call(server, "POST", "invite/proof", {"id": INVITE, "proof": "QUJD"}, maker)[0] == 404   # theirs only
    assert call(server, "POST", "invite/proof", {"id": INVITE, "proof": "QUJD"}, fa)[0] == 200
    assert call(server, "GET", f"boards/{BOARD}/invites", headers=maker)[1]["invites"][0]["proof"] == "QUJD"
    assert call(server, "DELETE", f"boards/{BOARD}/invites/{INVITE}", headers=maker)[0] == 200
    assert call(server, "GET", f"boards/{BOARD}/invites", headers=maker)[1]["invites"] == []


def test_invites_expire_and_are_limited(server, owner, monkeypatch):
    import uuid
    maker, auth, digest = _maker(server, owner)
    call(server, "POST", f"boards/{BOARD}/invites", {"id": INVITE, "digest": digest}, maker)
    boards._q("UPDATE board_invites SET expires=1 WHERE id=?", (INVITE,), write=True)
    st, said = call(server, "POST", "pair", {"invite": INVITE, "auth": auth, "name": "Geoff"})
    assert st == 403 and "expired" in said["error"]
    for i in range(boards.MAX_INVITES):
        assert call(server, "POST", f"boards/{BOARD}/invites", {"id": str(uuid.uuid4()), "digest": f"{i:064x}"},
                    maker)[0] == 200
    assert call(server, "POST", f"boards/{BOARD}/invites", {"id": str(uuid.uuid4()), "digest": "f" * 64}, maker)[0] == 413


def test_the_join_page_learns_which_app_to_offer_without_signing_in(server):
    w = Window(server.server_port)
    w.cookie = ""
    st, got = w.ask("GET", "/api/app")
    assert st == 200 and set(got) == {"app", "asks", "tailscale"}      # the last two are yes or no, nothing else


FILE = "3c1d9a0e-7b2f-4e8a-9d61-0f5e4c3b2a19"


def test_files_are_sealed_pieces_only_their_sender_puts(server, owner):
    import base64
    import time
    maker, auth, digest = _maker(server, owner)
    call(server, "POST", f"boards/{BOARD}/invites", {"id": INVITE, "digest": digest}, maker)
    friend = call(server, "POST", "pair", {"invite": INVITE, "auth": auth, "name": "Geoff"})[1]
    fa = {"Authorization": "Bearer " + friend["token"]}
    piece = lambda n: base64.b64encode(bytes([n]) * 100).decode()
    assert call(server, "POST", f"boards/{BOARD}/files", {"id": FILE, "size": 200, "chunks": 2}, fa)[0] == 404
    st, got = call(server, "POST", f"boards/{BOARD}/files", {"id": FILE, "size": 200, "chunks": 2}, maker)
    assert st == 200 and got["have"] == 0
    assert call(server, "POST", f"boards/{BOARD}/files", {"id": FILE, "size": 200, "chunks": 2}, maker)[0] == 200
    assert call(server, "POST", f"boards/{BOARD}/files", {"id": FILE, "size": 300, "chunks": 2}, maker)[0] == 409
    assert call(server, "PUT", f"boards/{BOARD}/files/{FILE}/2", {"data": piece(2)}, maker)[0] == 400
    assert call(server, "PUT", f"boards/{BOARD}/files/{FILE}/0", {"data": piece(0)}, maker)[0] == 200
    assert call(server, "PUT", f"boards/{BOARD}/files/{FILE}/1",
                {"data": base64.b64encode(b"x" * 101).decode()}, maker)[0] == 413          # past the size it said
    assert call(server, "PUT", f"boards/{BOARD}/files/{FILE}/1", {"data": piece(1)}, maker)[0] == 200
    boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)",
              (BOARD, friend["user"], time.time()), write=True)
    assert call(server, "GET", f"boards/{BOARD}/files/{FILE}/1", headers=fa) == (200, {"data": piece(1)})
    assert call(server, "PUT", f"boards/{BOARD}/files/{FILE}/1", {"data": piece(9)}, fa)[0] == 403   # not theirs
    assert call(server, "DELETE", f"boards/{BOARD}/files/{FILE}", headers=fa)[0] == 403
    assert call(server, "GET", f"boards/{BOARD}/files/{FILE}", headers=fa)[1]["have"] == 2
    assert call(server, "DELETE", f"boards/{BOARD}/files/{FILE}", headers=maker)[0] == 200
    assert call(server, "GET", f"boards/{BOARD}/files/{FILE}/0", headers=fa)[0] == 404


def test_files_count_against_the_makers_allowance(server, owner, monkeypatch):
    maker, _auth, _digest = _maker(server, owner)
    assert call(server, "POST", f"boards/{BOARD}/files", {"id": FILE, "size": boards.MAX_FILE + 1, "chunks": 200},
                maker)[0] == 413
    monkeypatch.setattr(boards, "MAX_OWNER_TOTAL", 1000)
    assert call(server, "POST", f"boards/{BOARD}/files", {"id": FILE, "size": 900, "chunks": 5}, maker)[0] == 200
    other = "9d2e4f6a-1b3c-4d5e-8f70-a1b2c3d4e5f6"
    assert call(server, "POST", f"boards/{BOARD}/files", {"id": other, "size": 200, "chunks": 1}, maker)[0] == 413
    assert call(server, "POST", f"boards/{BOARD}/files", {"id": other, "size": 100, "chunks": 5}, maker)[0] == 400   # pieces too small
    assert call(server, "DELETE", f"boards/{BOARD}", headers=maker)[0] == 200
    assert boards._q("SELECT COUNT(*) n FROM board_files")[0]["n"] == 0


def test_a_guest_sees_only_the_people_they_share_a_room_with(server, owner):
    """Dexter, in by a link, must not learn who else the owner has let onto this Loyd."""
    import time
    maker, auth, digest = _maker(server, owner)
    me = call(server, "GET", "me", headers=maker)[1]
    call(server, "POST", f"boards/{BOARD}/invites", {"id": INVITE, "digest": digest}, maker)
    friend = call(server, "POST", "pair", {"invite": INVITE, "auth": auth, "name": "Dexter"})[1]
    # someone else the owner let in, to another room
    other = "1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
    boards._q("INSERT INTO board_people (login, name, created) VALUES ('invite:' || ?, 'Geoff', ?)", (other, time.time()),
              write=True)
    fa = {"Authorization": "Bearer " + friend["token"]}
    names = lambda h: [p["name"] for p in call(server, "GET", "people", headers=h)[1]["people"]]  # noqa: E731
    assert names(fa) == [me["name"]]                                   # only whoever invited them
    assert sorted(names(maker)) == ["Dexter", "Geoff"]                  # the owner still sees everyone
    geoff = boards._one("SELECT id FROM board_people WHERE name='Geoff'")["id"]
    boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (BOARD, geoff, time.time()), write=True)
    boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (BOARD, friend["user"], time.time()),
              write=True)
    assert sorted(names(fa)) == sorted([me["name"], "Geoff"])          # now they share a room


def test_a_room_says_how_many_people_are_in_it(server, owner):
    """The count is what lets a device show a private room (only you) apart from a shared one."""
    import time
    maker, _auth, _digest = _maker(server, owner)
    card = lambda: call(server, "GET", "boards", headers=maker)[1]["boards"][0]  # noqa: E731
    assert card()["people"] == 1
    boards._q("INSERT INTO board_people (login, name, created) VALUES ('invite:x', 'Dexter', ?)", (time.time(),), write=True)
    dexter = boards._one("SELECT id FROM board_people WHERE name='Dexter'")["id"]
    boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (BOARD, dexter, time.time()), write=True)
    assert card()["people"] == 2


def test_a_guest_cannot_make_rooms_on_the_owners_loyd(server, owner):
    maker, auth, digest = _maker(server, owner)
    call(server, "POST", f"boards/{BOARD}/invites", {"id": INVITE, "digest": digest}, maker)
    friend = call(server, "POST", "pair", {"invite": INVITE, "auth": auth, "name": "Dexter"})[1]
    fa = {"Authorization": "Bearer " + friend["token"]}
    st, said = call(server, "POST", "boards", {"id": "2d3e4f5a-6b7c-4d8e-9f0a-1b2c3d4e5f60", "name_data": "AAAA"}, fa)
    assert st == 403 and "person who runs it" in said["error"]
    assert boards._one("SELECT COUNT(*) n FROM locked_boards")["n"] == 1


def test_the_window_gets_a_sealing_key_for_its_saved_room_keys(server, owner, tmp_path):
    import base64
    st, got = owner.post("/api/boards/wrap")
    assert st == 200 and len(base64.b64decode(got["key"])) == 32
    assert owner.post("/api/boards/wrap")[1] == got                             # the same key every time
    viewer = Window(server.server_port)
    viewer.post("/api/login", token="viewtoken")
    assert viewer.post("/api/boards/wrap")[0] == 403                           # read-only: no rooms device
    nobody = Window(server.server_port)
    assert nobody.post("/api/boards/wrap")[0] == 401
    assert call(server, "POST", "../api/boards/wrap")[0] != 200                # a room token is not a sign-in


# ── asking to connect (2027-01-02) ───────────────────────────────────────────

ASK = "5b0c1d6e-0f3a-4a57-9d0a-3f6f3c1f0a11"
SECRET = "ab" * 32


def _ask(server, aid=ASK, name="Dexter", headers=None, secret=SECRET):
    return call(server, "POST", "ask", {"id": aid, "digest": boards._digest(secret), "name": name,
                                        "label": "Pixel 9"}, headers)


def _phone(server, owner):
    code = owner.post("/api/boards/code")[1]["code"]
    return {"Authorization": "Bearer " + call(server, "POST", "pair", {"code": code})[1]["token"]}


def test_an_ask_gives_nothing_until_the_owner_says_yes(server, owner):
    assert _ask(server) == (200, {"ok": True, "days": boards.ASK_DAYS})
    assert call(server, "POST", "ask/state", {"id": ASK, "auth": SECRET}) == (200, {"state": "waiting"})
    st, said = call(server, "POST", "pair", {"ask": ASK, "auth": SECRET})
    assert st == 403 and "yes" in said["error"]
    assert call(server, "POST", "ask/state", {"id": ASK, "auth": "cd" * 32})[0] == 404     # not the phone that asked
    mine = _phone(server, owner)
    st, got = call(server, "GET", "asks", headers=mine)
    assert st == 200 and [(a["name"], a["label"], a["login"]) for a in got["asks"]] == [("Dexter", "Pixel 9", "")]
    st, yes = call(server, "POST", "asks/" + ASK, {"let": True}, mine)
    assert st == 200 and yes["user"]
    assert call(server, "GET", "asks", headers=mine)[1]["asks"] == []
    assert call(server, "POST", "ask/state", {"id": ASK, "auth": SECRET})[1] == {"state": "in"}
    st, paired = call(server, "POST", "pair", {"ask": ASK, "auth": SECRET, "label": "Pixel 9"})
    assert st == 200 and paired["name"] == "Dexter" and paired["user"] == yes["user"]
    theirs = {"Authorization": "Bearer " + paired["token"]}
    # a guest's standing: no rooms of their own here, nothing about the owner's network, no answering asks
    assert call(server, "GET", "nearby", headers=theirs)[0] == 403
    assert call(server, "GET", "asks", headers=theirs)[0] == 403
    assert _ask(server, "6b0c1d6e-0f3a-4a57-9d0a-3f6f3c1f0a12", "Mallory")[0] == 200
    assert call(server, "POST", "asks/6b0c1d6e-0f3a-4a57-9d0a-3f6f3c1f0a12", {"let": True}, theirs)[0] == 403
    # they see whoever let them in, so the two can compare codes, and nobody else
    assert [p["name"] for p in call(server, "GET", "people", headers=theirs)[1]["people"]] == ["andrew"]
    assert call(server, "POST", "asks/" + ASK, {"let": True}, mine)[0] == 404              # answered once


def test_a_no_is_heard_and_an_ask_can_be_taken_back(server, owner):
    mine = _phone(server, owner)
    _ask(server)
    assert call(server, "POST", "asks/" + ASK, {"let": "yes"}, mine)[0] == 400
    assert call(server, "POST", "asks/" + ASK, {"let": False}, mine)[0] == 200
    assert call(server, "POST", "ask/state", {"id": ASK, "auth": SECRET})[1] == {"state": "no"}
    st, said = call(server, "POST", "pair", {"ask": ASK, "auth": SECRET})
    assert st == 403 and "said no" in said["error"]
    assert call(server, "POST", "ask/drop", {"id": ASK, "auth": SECRET})[0] == 200
    assert call(server, "POST", "ask/state", {"id": ASK, "auth": SECRET})[0] == 404
    assert boards._q("SELECT COUNT(*) n FROM board_people WHERE login LIKE 'asked:%'")[0]["n"] == 0


def test_asks_are_checked_capped_and_run_out(server, owner, monkeypatch):
    assert call(server, "POST", "ask", {"id": ASK, "digest": "short", "name": "x"})[0] == 400
    assert call(server, "POST", "ask", {"id": ASK, "digest": boards._digest(SECRET), "name": "  "})[0] == 400
    assert call(server, "GET", "ask")[0] == 405
    monkeypatch.setattr(boards, "MAX_ASKS", 2)
    assert _ask(server, ASK)[0] == 200 and _ask(server, ASK)[0] == 409
    assert _ask(server, ASK[:-1] + "2")[0] == 200
    assert _ask(server, ASK[:-1] + "3")[0] == 429
    boards._q("UPDATE board_asks SET expires=1", write=True)
    assert call(server, "POST", "ask/state", {"id": ASK, "auth": SECRET})[0] == 404
    assert _ask(server, ASK[:-1] + "3")[0] == 200


def test_tailscale_names_who_is_asking_and_one_login_asks_once(server, owner, monkeypatch):
    who = {"Tailscale-User-Login": "Dexter@Example.com"}
    _ask(server, headers=who)
    assert boards.waiting_asks()[0]["login"] == ""              # tailscale serve isn't the only way in: not trusted
    boards._q("DELETE FROM board_asks", write=True)
    monkeypatch.setenv("LOYD_TAILSCALE_SIGNIN", "on")
    _ask(server, headers=who)
    _ask(server, ASK[:-1] + "2", "Dex", headers=who)
    assert [(a["name"], a["login"]) for a in boards.waiting_asks()] == [("Dex", "dexter@example.com")]


def test_the_window_answers_asks_too_and_only_an_operator(server, owner):
    _ask(server)
    viewer = Window(server.server_port)
    viewer.post("/api/login", token="viewtoken")
    assert viewer.get("/api/boards/asks")[0] == 403
    assert viewer.post("/api/boards/asks", id=ASK, let=True)[0] == 403
    st, got = owner.get("/api/boards/asks")
    assert st == 200 and got["asks"][0]["name"] == "Dexter"
    assert owner.post("/api/boards/asks", id=ASK, let=True)[0] == 200
    assert owner.get("/api/boards/asks")[1]["asks"] == []
    assert call(server, "POST", "pair", {"ask": ASK, "auth": SECRET})[1]["name"] == "Dexter"
    st, said = owner.post("/api/boards/asks", id=ASK, let=True)
    assert st == 404 and said["error"].startswith("That ask")


def test_the_app_door_says_this_loyd_takes_asks(server, monkeypatch):
    st, got = Window(server.server_port).get("/api/app")
    assert st == 200 and got["asks"] is True and got["tailscale"] is False
    monkeypatch.setenv("LOYD_TAILSCALE_SIGNIN", "on")
    assert Window(server.server_port).get("/api/app")[1]["tailscale"] is True
