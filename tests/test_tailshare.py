"""The Tailscale handshake for room invites (tailshare.py + the doors in gui.py): the owner pastes a
Tailscale key once, and each room invite goes out with its own one-time link that shares this machine
with the friend. Tailscale is faked here with a tiny server in the shapes its API answers with
(publicapi/device.md and deviceinvites.md in tailscale/tailscale)."""
import hashlib
import http.client
import json
import os
import stat
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest

import boards
import gui
import secretguard
import tailshare
import tools
from test_gui import Quiet, Window, serve, server, owner  # noqa: F401  (fixtures)

API_KEY = "tskey-api-kABC123CNTRL-goodgoodgoodgood"
CLIENT = "tskey-client-kCLIENT9CNTRL-secretsecretsecret"
HOST = {"Host": "tokyo7.tail1234.ts.net:8931", "X-Forwarded-Proto": "https"}


@pytest.fixture
def tailscale(monkeypatch):
    """Tailscale's API: devices, device invites, and the OAuth token door."""
    ran, invites = [], {}

    class H(Quiet):
        def _ok(self, scope="device_invites"):
            auth = self.headers.get("Authorization") or ""
            if auth == "Bearer " + API_KEY:
                return True
            if auth == "Bearer access-1" and scope in srv.scopes:
                return True
            self.reply({"message": "forbidden"}, 403 if auth == "Bearer access-1" else 401)
            return False

        def do_GET(self):
            path = urlsplit(self.path).path
            ran.append(("GET", path))
            if path == "/api/v2/tailnet/-/devices":
                return self._ok("devices:core:read") and self.reply({"devices": srv.devices})
            if path.startswith("/api/v2/device-invites/"):
                inv = invites.get(path.rsplit("/", 1)[1])
                return self._ok() and (self.reply(inv) if inv else self.reply({"message": "gone"}, 404))
            self.reply({}, 404)

        def do_POST(self):
            path = urlsplit(self.path).path
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if path == "/api/v2/oauth/token":
                form = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
                ran.append(("POST", path, form.get("client_id")))
                if form.get("client_secret") != CLIENT or form.get("grant_type") != "client_credentials":
                    return self.reply({"message": "bad client"}, 401)
                return self.reply({"access_token": "access-1", "token_type": "Bearer", "expires_in": 3600})
            body = json.loads(raw or b"null")
            ran.append(("POST", path, body))
            if path == "/api/v2/device/nTOKYO7CNTRL/device-invites":
                if not self._ok():
                    return
                n = str(len(invites) + 1)
                invites[n] = {"id": n, "deviceId": "nTOKYO7CNTRL", "multiUse": body[0].get("multiUse"),
                              "allowExitNode": body[0].get("allowExitNode"), "accepted": False,
                              "inviteUrl": "https://login.tailscale.com/admin/invite/code" + n}
                return self.reply([invites[n]])
            self.reply({}, 404)

        def do_DELETE(self):
            path = urlsplit(self.path).path
            ran.append(("DELETE", path))
            if self._ok():
                invites.pop(path.rsplit("/", 1)[1], None)
                self.reply({}, 200)
    srv = serve(H)
    srv.ran, srv.invites, srv.scopes = ran, invites, {"devices:core:read", "device_invites"}
    srv.devices = [
        {"id": "1", "nodeId": "nTOKYO7CNTRL", "name": "tokyo7.tail1234.ts.net", "hostname": "Tokyo7", "addresses": ["100.94.73.80", "fd7a::1"]},
        {"id": "2", "nodeId": "nBOXCNTRL", "name": "binsky-box.tail1234.ts.net", "hostname": "binsky-box", "addresses": ["100.93.90.120"]},
        {"id": "3", "nodeId": "nFRIENDCNTRL", "name": "pal.tail9999.ts.net", "isExternal": True, "addresses": ["100.1.1.1"]}]
    monkeypatch.setattr(tailshare, "API", f"http://127.0.0.1:{srv.server_port}/api/v2")
    monkeypatch.setattr(tailshare, "FRESH_S", 0)
    tailshare._access.clear()
    yield srv
    srv.shutdown()


def token_for(person):
    raw = "hihilk_" + os.urandom(16).hex()
    boards._q("INSERT INTO board_tokens (person, label, digest, created) VALUES (?,?,?,?)",
              (person, "t", boards._digest(raw), time.time()), write=True)
    return raw


def room(srv, method, path, token, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=30)
    c.request(method, "/ideas/api/" + path, json.dumps(body) if body is not None else None,
              {"Authorization": "Bearer " + token, "Content-Type": "application/json", **HOST, **(headers or {})})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


@pytest.fixture
def made(server, owner):
    """A room binsky made, with one open invite; a second person this Loyd signed in; and a guest."""
    me = boards._person_row("window:andrew", "Andrew")
    other = boards._person_row("tailscale:kin@example.com", "Kin")
    guest = boards._person_row("invite:" + str(uuid.uuid4()), "Dexter")
    board, theirs = str(uuid.uuid4()), str(uuid.uuid4())
    for b, who, people in ((board, me, (me, other, guest)), (theirs, guest, (guest,))):
        boards._q("INSERT INTO locked_boards (id, owner, name_data, created) VALUES (?,?,?,?)", (b, who, "x", time.time()), write=True)
        for p in people:
            boards._q("INSERT INTO board_members (board, person, created) VALUES (?,?,?)", (b, p, time.time()), write=True)
    out = {"board": board, "theirs": theirs, "me": token_for(me), "other": token_for(other), "guest": token_for(guest)}

    def invite(b=board, tok=None):
        iid = str(uuid.uuid4())
        st, _ = room(server, "POST", f"boards/{b}/invites", tok or out["me"], {"id": iid, "digest": hashlib.sha256(iid.encode()).hexdigest()})
        assert st == 200
        return iid
    out["invite"] = invite
    return out


def connect(owner, key=API_KEY, **more):
    return owner.ask("POST", "/api/share", {"key": key, **more}, HOST)


def test_the_owner_connects_once_and_the_key_stays_on_the_box(server, owner, tailscale, tmp_path):
    assert owner.ask("GET", "/api/share", None, HOST)[1]["on"] is False
    st, got = connect(owner)
    assert st == 200 and got["on"] and got["device"] == "tokyo7.tail1234.ts.net" and got["kind"] == "token"
    assert got["reach"] == "https://tokyo7.tail1234.ts.net:8931"
    assert json.loads(got["rule"]) == {"src": ["autogroup:shared"], "dst": ["100.94.73.80"], "ip": ["tcp:8931"]}
    assert API_KEY not in json.dumps(got)
    path = tmp_path / "gui-tailscale.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600 and json.loads(path.read_text())["device"]["id"] == "nTOKYO7CNTRL"
    assert secretguard.PLACES.search("cat /data/gui-tailscale.json")
    st, got = owner.ask("GET", "/api/share", None, HOST)
    assert got["on"] and API_KEY not in json.dumps(got)
    assert owner.post("/api/share/off")[1]["on"] is False and not path.exists()


def test_only_an_operator_connects_and_a_bad_key_says_so(server, owner, tailscale):
    viewer = Window(server.server_port)
    viewer.post("/api/login", token="viewtoken")
    assert viewer.ask("POST", "/api/share", {"key": API_KEY}, HOST)[0] == 403
    assert viewer.ask("GET", "/api/share", None, HOST)[0] == 403
    st, said = connect(owner, "hunter2")
    assert st == 400 and "tskey-client-" in said["error"]
    st, said = connect(owner, "tskey-api-kABC123CNTRL-wrongwrongwrong")
    assert st == 502 and "refused" in said["error"] and not tailshare.on()


def test_a_window_on_this_computer_asks_which_machine(server, owner, tailscale, monkeypatch):
    st, got = owner.post("/api/share", key=API_KEY)                 # 127.0.0.1, no phone address saved
    assert st == 200 and got == {"which": ["binsky-box.tail1234.ts.net", "tokyo7.tail1234.ts.net"]}      # never a friend's machine
    assert not tailshare.on()
    st, got = owner.post("/api/share", key=API_KEY, device="binsky-box.tail1234.ts.net")
    assert st == 200 and got["device"] == "binsky-box.tail1234.ts.net"
    monkeypatch.setattr(tools, "HOSTED", True)                      # a hosted copy shares only the machine it is on
    tailshare.forget()
    st, said = owner.post("/api/share", key=API_KEY, device="binsky-box.tail1234.ts.net")
    assert st == 409 and not tailshare.on()


def test_an_oauth_client_secret_buys_its_own_token(server, owner, tailscale):
    st, got = connect(owner, CLIENT)
    assert st == 200 and got["kind"] == "oauth" and got["device"] == "tokyo7.tail1234.ts.net"
    assert ("POST", "/api/v2/oauth/token", "kCLIENT9CNTRL") in tailscale.ran
    assert sum(1 for r in tailscale.ran if r[1] == "/api/v2/oauth/token") == 1


def test_an_invite_goes_out_with_its_own_share_link(server, owner, tailscale, made):
    st, got = room(server, "GET", "share", made["me"])
    assert st == 200 and got["on"] is False and got["reach"] == "https://tokyo7.tail1234.ts.net:8931"
    iid = made["invite"]()
    st, said = room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", made["me"])
    assert st == 404 and "isn't connected" in said["error"]
    connect(owner)
    assert room(server, "GET", "share", made["me"])[1]["device"] == "tokyo7.tail1234.ts.net"
    st, got = room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", made["me"])
    assert st == 200 and got["url"] == "https://login.tailscale.com/admin/invite/code1"
    assert tailscale.ran[-1] == ("POST", "/api/v2/device/nTOKYO7CNTRL/device-invites", [{"multiUse": False, "allowExitNode": False}])
    assert room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", made["me"])[1]["url"] == got["url"]
    assert len(tailscale.invites) == 1                               # asked twice, made once
    assert room(server, "GET", f"boards/{made['board']}/shares", made["me"])[1] == {"shares": {iid: {"state": "waiting", "by": ""}}}
    tailscale.invites["1"].update(accepted=True, acceptedBy={"id": 7, "loginName": "dexter@example.com"})
    assert room(server, "GET", f"boards/{made['board']}/shares", made["me"])[1]["shares"][iid] == {"state": "accepted", "by": "dexter@example.com"}


def test_a_guest_never_shares_the_machine(server, owner, tailscale, made):
    connect(owner)
    iid = made["invite"]()
    assert room(server, "GET", "share", made["guest"])[1]["on"] is False
    assert room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", made["guest"])[0] == 403
    assert room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", made["other"])[0] == 403     # in the room, didn't make it
    assert room(server, "GET", f"boards/{made['board']}/shares", made["other"])[0] == 403
    own = made["invite"](made["theirs"], made["guest"])                # a room the guest somehow made: still no
    assert room(server, "POST", f"boards/{made['theirs']}/invites/{own}/share", made["guest"])[0] == 403
    assert room(server, "POST", f"boards/{made['board']}/invites/{uuid.uuid4()}/share", made["me"])[0] == 404
    assert room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", "hihilk_nope")[0] == 401
    assert tailscale.invites == {}


def test_taking_an_invite_back_takes_an_unused_share_link_back(server, owner, tailscale, made):
    connect(owner)
    a, b = made["invite"](), made["invite"]()
    for i in (a, b):
        assert room(server, "POST", f"boards/{made['board']}/invites/{i}/share", made["me"])[0] == 200
    tailscale.invites["2"].update(accepted=True, acceptedBy={"loginName": "dexter@example.com"})
    room(server, "GET", f"boards/{made['board']}/shares", made["me"])
    assert room(server, "DELETE", f"boards/{made['board']}/invites/{a}", made["me"])[0] == 200
    assert room(server, "DELETE", f"boards/{made['board']}/invites/{b}", made["me"])[0] == 200
    assert list(tailscale.invites) == ["2"]                           # the accepted share stays: unsharing is done in Tailscale
    assert room(server, "GET", f"boards/{made['board']}/shares", made["me"])[1] == {"shares": {}}


def test_a_key_tailscale_wont_let_share_says_what_to_do(server, owner, tailscale, made):
    tailscale.scopes.discard("device_invites")
    assert connect(owner, CLIENT)[0] == 200                           # reading machines still works
    iid = made["invite"]()
    st, said = room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", made["me"])
    assert st == 502 and "Device Invites" in said["error"] and "API access token" in said["error"]


def test_a_used_invite_gets_no_share_link(server, owner, tailscale, made):
    connect(owner)
    iid = made["invite"]()
    boards._q("UPDATE board_invites SET person=1 WHERE id=?", (iid,), write=True)
    assert room(server, "POST", f"boards/{made['board']}/invites/{iid}/share", made["me"])[0] == 409
