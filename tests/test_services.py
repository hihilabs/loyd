"""Task services in the Hi Hi window (services.py + gui.ServicePlace): Google Tasks and Todoist
show up as places whose lists are projects, through one button. Both are faked here with
tiny servers in the shapes their real APIs answer with."""
import http.client
import json
import os
import stat
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

import gui
import services
import tools
from test_gui import Quiet, Window, serve


@pytest.fixture
def todoist(monkeypatch):
    """Todoist's API v1: projects and open tasks, in pages of {"results", "next_cursor"}."""
    ran = []
    tasks = [{"id": "t1", "project_id": "p1", "content": "Buy paper", "description": "A5, 200 sheets",
              "priority": 4, "due": {"date": "2027-01-03"}, "checked": False},
             {"id": "t2", "project_id": "p1", "content": "Call the printer", "priority": 1, "due": None, "checked": False},
             {"id": "t3", "project_id": "p2", "content": "Other list", "priority": 1, "checked": False}]

    class H(Quiet):
        def _ok(self):
            if self.headers.get("Authorization") != "Bearer todo-good":
                self.reply({"error": "Unauthorized"}, 401)
                return False
            return True

        def do_GET(self):
            if not self._ok():
                return
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            ran.append(("GET", u.path, q))
            if u.path == "/api/v1/projects":
                if q.get("cursor") != "c2":             # two pages, to prove they are followed
                    return self.reply({"results": [{"id": "p1", "name": "Zine"}], "next_cursor": "c2"})
                return self.reply({"results": [{"id": "p2", "name": "Home"}, {"id": "p3", "name": "Old", "is_archived": True}],
                                   "next_cursor": None})
            if u.path == "/api/v1/tasks":
                hits = [t for t in tasks if not t["checked"] and q.get("project_id") in (None, t["project_id"])]
                return self.reply({"results": hits, "next_cursor": None})
            self.reply({}, 404)

        def do_POST(self):
            if not self._ok():
                return
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else {}
            ran.append(("POST", self.path, body))
            if self.path == "/api/v1/tasks":
                t = {"id": f"t{len(tasks) + 1}", "checked": False, "priority": 1, **body}
                tasks.append(t)
                return self.reply(t)
            for t in tasks:
                if self.path == f"/api/v1/tasks/{t['id']}/close":
                    t["checked"] = True
                    return self.reply({}, 204)
                if self.path == f"/api/v1/tasks/{t['id']}/reopen":
                    t["checked"] = False
                    return self.reply({}, 204)
            self.reply({}, 404)
    srv = serve(H)
    srv.ran, srv.tasks = ran, tasks
    monkeypatch.setattr(services.Todoist, "API", f"http://127.0.0.1:{srv.server_port}/api/v1")
    yield srv
    srv.shutdown()


@pytest.fixture
def google(monkeypatch):
    """Google's token endpoint and the Tasks API v1."""
    ran, grants = [], {"refresh": "rt-good"}
    items = {"L1": [{"id": "g1", "title": "Renew passport", "notes": "before March", "status": "needsAction",
                     "due": "2027-02-01T00:00:00.000Z", "webViewLink": "https://tasks.google.com/task/g1"},
                    {"id": "g2", "title": "Done one", "status": "completed"},
                    {"id": "g3", "title": "", "status": "needsAction"}]}          # Google keeps empty rows

    class H(Quiet):
        def _bearer(self):
            if self.headers.get("Authorization") != "Bearer at-good":
                self.reply({"error": {"message": "Invalid Credentials"}}, 401)
                return False
            return True

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/token":
                f = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
                ran.append(("token", f))
                if f.get("client_secret") != "sekrit":
                    return self.reply({"error": "invalid_client"}, 401)
                if f["grant_type"] == "authorization_code" and f.get("code") == "good" and f.get("code_verifier"):
                    return self.reply({"access_token": "at-good", "expires_in": 3600, "refresh_token": grants["refresh"]})
                if f["grant_type"] == "refresh_token" and f.get("refresh_token") == grants["refresh"]:
                    return self.reply({"access_token": "at-good", "expires_in": 3600})
                return self.reply({"error": "invalid_grant"}, 400)
            if not self._bearer():
                return
            body = json.loads(raw or b"{}")
            ran.append(("POST", self.path, body))
            lid = self.path.split("/")[4]
            t = {"id": f"g{sum(map(len, items.values())) + 1}", "status": "needsAction", **body}
            items[lid].append(t)
            self.reply(t)

        def do_GET(self):
            if not self._bearer():
                return
            u = urlsplit(self.path)
            ran.append(("GET", u.path, parse_qs(u.query)))
            if u.path == "/tasks/v1/users/@me/lists":
                return self.reply({"items": [{"id": "L1", "title": "My Tasks"}]})
            lid = u.path.split("/")[4]
            self.reply({"items": items.get(lid, [])})

        def do_PATCH(self):
            if not self._bearer():
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            ran.append(("PATCH", self.path, body))
            lid, tid = self.path.split("/")[4], self.path.split("/")[6]
            for t in items[lid]:
                if t["id"] == tid:
                    t["status"] = body["status"]
            self.reply({})
    srv = serve(H)
    base = f"http://127.0.0.1:{srv.server_port}"
    srv.ran, srv.grants, srv.items = ran, grants, items
    monkeypatch.setattr(services.Google, "TOKEN", base + "/token")
    monkeypatch.setattr(services.Google, "API", base + "/tasks/v1")
    yield srv
    srv.shutdown()


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:mastertoken,eve:r:viewtoken")
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    srv = gui.Server(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    yield srv
    srv.shutdown()


def signed_in(server, token):
    w = Window(server.server_port)
    assert w.post("/api/login", token=token)[0] == 200
    return w


@pytest.fixture
def owner(server):
    return signed_in(server, "mastertoken")


@pytest.fixture
def viewer(server):
    return signed_in(server, "viewtoken")


def browse(server, path):
    """The system browser coming back from Google: no cookie, no window header."""
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=20)
    c.request("GET", path)
    r = c.getresponse()
    return r.status, r.read()


def tool(w, place, name, **args):
    return w.post("/api/tool", place=place, name=name, args=args)


# ── Todoist: one token ───────────────────────────────────────────────────────

def test_todoist_lists_are_projects_and_its_tasks_are_tasks(owner, todoist):
    code, p = owner.post("/api/places", service="todoist", token="todo-good")
    assert code == 200, p
    assert (p["kind"], p["service"], p["label"], p["name"]) == ("node", "todoist", "Todoist", "Todoist")
    code, info = owner.get(f"/api/place?place={p['id']}")
    assert [(x["name"], x["open"]) for x in info["projects"]] == [("Zine", 2), ("Home", 1)]   # archived one left out
    assert not info["shell"] and "update_task" in info["can"] and "create_task" in info["can"]
    zine = info["projects"][0]["id"]
    code, proj = owner.get(f"/api/project?place={p['id']}&id={zine}")
    assert [(t["title"], t["status"], t["priority"], t["due"]) for t in proj["tasks"]] == [
        ("Buy paper", "todo", "urgent", "2027-01-03"), ("Call the printer", "todo", "", None)]
    assert proj["description"].startswith("A list in Todoist")
    first = proj["tasks"][0]["id"]
    code, t = owner.get(f"/api/task?place={p['id']}&id={first}")
    assert (t["title"], t["about"]) == ("Buy paper", "A5, 200 sheets")


def test_ticking_and_adding_change_todoist_too(owner, todoist):
    p = owner.post("/api/places", service="todoist", token="todo-good")[1]
    zine = owner.get(f"/api/place?place={p['id']}")[1]["projects"][0]["id"]
    tasks = owner.get(f"/api/project?place={p['id']}&id={zine}")[1]["tasks"]
    r = tool(owner, p["id"], "update_task", task_id=tasks[1]["id"], status="done")[1]
    assert json.loads(r["text"])["status"] == "done"
    assert ("POST", "/api/v1/tasks/t2/close", {}) in todoist.ran
    r = tool(owner, p["id"], "update_task", task_id=tasks[1]["id"], status="doing")[1]
    assert r["text"].startswith("ERROR: Todoist only knows open and done")
    r = tool(owner, p["id"], "create_task", project_id=zine, title="Fold  them", priority="high")[1]
    assert "created" in json.loads(r["text"])
    made = todoist.tasks[-1]
    assert (made["content"], made["project_id"], made["priority"]) == ("Fold them", "p1", 3)


def test_a_wrong_todoist_token_is_never_kept(owner, todoist, server):
    code, r = owner.post("/api/places", service="todoist", token="todo-bad")
    assert code == 502 and "refused the key" in r["error"]
    assert [p["id"] for p in owner.get("/api/me")[1]["places"]] == ["local"]
    assert owner.post("/api/places", service="todoist", token="two words")[0] == 502


def test_a_viewer_can_look_but_not_connect_or_tick(owner, viewer, todoist):
    assert viewer.post("/api/places", service="todoist", token="todo-good")[0] == 403
    p = owner.post("/api/places", service="todoist", token="todo-good")[1]
    zine = viewer.get(f"/api/place?place={p['id']}")[1]["projects"][0]["id"]
    tasks = viewer.get(f"/api/project?place={p['id']}&id={zine}")[1]["tasks"]
    r = tool(viewer, p["id"], "update_task", task_id=tasks[0]["id"], status="done")[1]
    assert r["text"].startswith("DENIED")
    assert not any(x[1].endswith("/close") for x in todoist.ran)


def test_the_key_stays_in_the_places_file_and_the_numbers_last(owner, todoist, server, tmp_path):
    p = owner.post("/api/places", service="todoist", token="todo-good")[1]
    zine = owner.get(f"/api/place?place={p['id']}")[1]["projects"][0]["id"]
    before = owner.get(f"/api/project?place={p['id']}&id={zine}")[1]["tasks"]
    assert "todo-good" not in json.dumps(owner.get("/api/me")[1])
    path = os.path.join(gui.state_dir(), "gui-places.json")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    again = gui.Places().get(p["id"])                          # after a restart
    assert again.service == "todoist"
    after = gui.get_project(again, zine, {"user": "andrew", "operator": True})["tasks"]
    assert [t["id"] for t in after] == [t["id"] for t in before]


def test_a_hosted_copy_offers_hi_hi_only(owner, todoist, monkeypatch):
    monkeypatch.setattr(tools, "HOSTED", True)
    assert owner.post("/api/places", service="todoist", token="todo-good")[0] == 403
    assert owner.post("/api/services/start", service="google", client_id="x.apps.googleusercontent.com",
                      client_secret="s")[0] == 403


# ── Google Tasks: a trip through the browser ─────────────────────────────────

def start(w, **extra):
    body = {"service": "google", "client_id": "123-abc.apps.googleusercontent.com", "client_secret": "sekrit",
            "back": "http://127.0.0.1:8849", **extra}
    code, r = w.post("/api/services/start", **body)
    assert code == 200, r
    return r, {k: v[0] for k, v in parse_qs(urlsplit(r["url"]).query).items()}


def test_google_sign_in_comes_back_to_this_box_and_needs_no_cookie(owner, google, server):
    r, asked = start(owner)
    assert asked["redirect_uri"] == "http://127.0.0.1:8849/oauth/google"
    assert (asked["scope"], asked["code_challenge_method"], asked["access_type"]) == (services.Google.SCOPE, "S256", "offline")
    assert asked["state"] == r["state"]
    assert owner.get(f"/api/services/wait?state={r['state']}")[1] == {"place": None, "error": None}
    status, page = browse(server, f"/oauth/google?state={r['state']}&code=good")
    assert status == 200 and b"Google Tasks is connected" in page
    swapped = next(f for k, f in google.ran if k == "token")
    assert swapped["redirect_uri"] == asked["redirect_uri"] and swapped["code_verifier"]
    p = owner.get(f"/api/services/wait?state={r['state']}")[1]["place"]
    assert (p["service"], p["name"]) == ("google", "Google Tasks")
    info = owner.get(f"/api/place?place={p['id']}")[1]
    assert [(x["name"], x["open"]) for x in info["projects"]] == [("My Tasks", 1)]
    proj = owner.get(f"/api/project?place={p['id']}&id={info['projects'][0]['id']}")[1]
    assert [(t["title"], t["status"], t["due"]) for t in proj["tasks"]] == [
        ("Renew passport", "todo", "2027-02-01"), ("Done one", "done", None)]
    # once only
    assert browse(server, f"/oauth/google?state={r['state']}&code=good")[0] == 400


def test_a_made_up_or_refused_trip_connects_nothing(owner, google, server):
    assert browse(server, "/oauth/google?state=nope&code=good")[0] == 400
    r, _ = start(owner)
    status, page = browse(server, f"/oauth/google?state={r['state']}&error=access_denied")
    assert status == 400 and b"didn&#x27;t let" in page
    assert "didn't let" in owner.get(f"/api/services/wait?state={r['state']}")[1]["error"]
    assert [p["id"] for p in owner.get("/api/me")[1]["places"]] == ["local"]
    other = signed_in(server, "viewtoken")
    assert other.get(f"/api/services/wait?state={r['state']}")[0] == 404    # someone else's trip


def test_a_phone_pastes_the_address_the_browser_landed_on(owner, google):
    r, asked = start(owner, back="https://binsky-box.tail.ts.net")          # not this box's own loopback
    assert asked["redirect_uri"].startswith("http://127.0.0.1:")
    assert owner.post("/api/services/finish", state=r["state"], pasted="http://127.0.0.1:1/oauth/google?state=x&code=good")[0] == 400
    code, w = owner.post("/api/services/finish", state=r["state"],
                         pasted=f"{asked['redirect_uri']}?state={r['state']}&code=good&scope=x")
    assert code == 200 and w["place"]["service"] == "google"


def test_ticking_in_google_and_signing_in_again_keeps_the_numbers(owner, google, server):
    r, _ = start(owner)
    browse(server, f"/oauth/google?state={r['state']}&code=good")
    p = owner.get(f"/api/services/wait?state={r['state']}")[1]["place"]
    lid = owner.get(f"/api/place?place={p['id']}")[1]["projects"][0]["id"]
    tasks = owner.get(f"/api/project?place={p['id']}&id={lid}")[1]["tasks"]
    tool(owner, p["id"], "update_task", task_id=tasks[0]["id"], status="done")
    assert ("PATCH", "/tasks/v1/lists/L1/tasks/g1", {"status": "completed"}) in google.ran
    tool(owner, p["id"], "update_task", task_id=tasks[0]["id"], status="todo")
    assert ("PATCH", "/tasks/v1/lists/L1/tasks/g1", {"status": "needsAction", "completed": None}) in google.ran
    # Google drops the key (7 days in Testing): the window says so, in words
    place = server.places.get(p["id"])
    google.grants["refresh"] = "rt-new"
    place.client._access = ""
    code, err = owner.get(f"/api/project?place={p['id']}&id={lid}")
    assert code == 502 and "Sign in again" in err["error"]
    r2, asked = start(owner, place=p["id"], client_id="", client_secret="")   # kept from before
    assert asked["client_id"] == "123-abc.apps.googleusercontent.com"
    browse(server, f"/oauth/google?state={r2['state']}&code=good")
    assert owner.get(f"/api/services/wait?state={r2['state']}")[1]["place"]["id"] == p["id"]
    again = owner.get(f"/api/project?place={p['id']}&id={lid}")[1]["tasks"]
    assert [t["id"] for t in again] == [t["id"] for t in tasks]
    assert [x["id"] for x in owner.get("/api/me")[1]["places"]] == ["local", p["id"]]


def test_google_wants_a_real_client_id(owner, google):
    code, r = owner.post("/api/services/start", service="google", client_id="not-a-client", client_secret="s")
    assert code == 400 and "googleusercontent" in r["error"]
