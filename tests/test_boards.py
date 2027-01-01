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
    assert st == 200 and set(got) == {"app"}
