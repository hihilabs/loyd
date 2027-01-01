"""Project rooms (rooms.py): a project points at one locked board on this Loyd. Only the pointer
and what the board server knows without a key (counts, last date) ever reach the window."""
import time
import uuid

from test_gui import Window, server, owner, viewer  # noqa: F401  (fixtures)

import localbrain


def board(members=(), notes=0):
    """A locked board as the board server holds it: sealed bytes nobody here can open."""
    bid = str(uuid.uuid4())
    localbrain._q("INSERT INTO locked_boards (id, owner, name_data, created) VALUES (?,?,?,?)",
                  (bid, 1, "c2VhbGVk", time.time()), write=True)
    for p in members:
        localbrain._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (bid, p, time.time()), write=True)
    for n in range(notes):
        localbrain._q("INSERT INTO board_items (board, item, author, author_person, epoch, data, seq, created, updated) "
                      "VALUES (?,?,?,?,?,?,?,?,?)", (bid, str(uuid.uuid4()), 1, "p", 1, "c2VhbGVk", n + 1,
                                                     time.time(), time.time()), write=True)
    return bid


def test_a_project_has_no_room_until_one_is_tied(server, owner):
    st, got = owner.get("/api/room?place=local&id=5")
    assert st == 200 and got == {"room": None, "rooms": True}


def test_tie_shows_counts_but_nothing_sealed(server, owner):
    bid = board(members=(1, 2), notes=3)
    st, got = owner.post("/api/room", place="local", id="5", board=bid, name="Community Playlist")
    assert st == 200 and got["room"]["board"] == bid and got["room"]["notes"] == 3 and got["room"]["people"] == 2
    room = owner.get("/api/room?place=local&id=5")[1]["room"]
    assert room["last"] == time.strftime("%Y-%m-%d", time.gmtime()) and "data" not in str(room)


def test_only_a_board_on_this_loyd_and_only_one_project_each(server, owner):
    assert owner.post("/api/room", place="local", id="5", board=str(uuid.uuid4()))[0] == 400
    bid = board()
    assert owner.post("/api/room", place="local", id="5", board=bid, name="Five")[0] == 200
    st, said = owner.post("/api/room", place="local", id="6", board=bid)
    assert st == 400 and "Five" in said["error"]
    assert owner.post("/api/room", place="local", id="5", board=bid, name="Five")[0] == 200   # again: no change


def test_viewers_see_a_room_but_cannot_tie_or_untie(server, owner, viewer):
    bid = board()
    owner.post("/api/room", place="local", id="5", board=bid)
    assert viewer.get("/api/room?place=local&id=5")[1]["room"]["board"] == bid
    assert viewer.post("/api/room", place="local", id="5", board=board())[0] == 403
    assert viewer.post("/api/room", place="local", id="5")[0] == 403


def test_untie_keeps_the_board_and_a_deleted_board_unties_itself(server, owner):
    bid = board()
    owner.post("/api/room", place="local", id="5", board=bid)
    assert owner.post("/api/room", place="local", id="5")[1] == {"room": None}
    assert owner.get("/api/room?place=local&id=5")[1]["room"] is None
    assert localbrain._q("SELECT id FROM locked_boards WHERE id=?", (bid,))
    owner.post("/api/room", place="local", id="5", board=bid)
    localbrain._q("DELETE FROM locked_boards WHERE id=?", (bid,), write=True)
    assert owner.get("/api/room?place=local&id=5")[1]["room"] is None
    assert not localbrain._q("SELECT * FROM project_rooms")


def test_the_phone_learns_which_of_its_boards_are_rooms(server, owner):
    code = owner.post("/api/boards/code")[1]["code"]
    phone = Window(server.server_port)
    paired = phone.ask("POST", "/ideas/api/pair", {"code": code})[1]
    me = {"Authorization": "Bearer " + paired["token"]}
    mine, theirs = board(members=(paired["user"],)), board(members=(999,))
    owner.post("/api/room", place="local", id="5", board=mine, name="Community Playlist")
    owner.post("/api/room", place="local", id="6", board=theirs, name="Secret")
    st, got = phone.ask("GET", "/ideas/api/rooms", headers=me)
    assert st == 200 and got["rooms"] == [{"board": mine, "place": "local", "project": "5", "name": "Community Playlist"}]
    assert phone.ask("GET", "/ideas/api/rooms")[0] == 401


def test_the_ideas_page_lists_every_room_with_counts_only(server, owner, viewer):
    assert owner.get("/api/rooms") == (200, {"rooms": []})
    a, b = board(members=(1, 2), notes=2), board(members=(1,))
    owner.post("/api/room", place="local", id="5", board=a, name="Shed build")
    owner.post("/api/room", place="local", id="6", board=b, name="Gig night")
    st, got = owner.get("/api/rooms")
    assert st == 200 and [r["name"] for r in got["rooms"]] == ["Gig night", "Shed build"]      # newest first
    shed = got["rooms"][1]
    assert (shed["board"], shed["notes"], shed["people"], shed["project"]) == (a, 2, 2, "5") and "c2VhbGVk" not in str(got)
    assert viewer.get("/api/rooms")[1] == got                                                  # reading is fine
