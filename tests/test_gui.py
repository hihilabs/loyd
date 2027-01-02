"""The Loyd window (gui.py): who gets in, what asks first, and local, Hi Hi and node projects
side by side. Another Loyd is faked with a tiny MCP server; the model with a tiny
Ollama."""
import http.client
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import gui
import localbrain
import tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    return srv


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def body(self):
        return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

    def reply(self, data, status=200, **headers):
        raw = json.dumps(data).encode()
        self.send_response(status)
        for k, v in {"Content-Length": str(len(raw)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture
def node():
    """Another Loyd's MCP address. Remembers every tool call it ran."""
    ran = []
    names = ["list_projects", "get_project", "project_brief", "create_task", "run_shell", "restart_container",
             "ops_disk_usage", "read_file", "mystery"]

    class H(Quiet):
        def do_POST(self):
            m = self.body()
            if self.headers.get("Authorization") != "Bearer nodetoken":
                return self.reply({}, 401)
            if self.path == "/moved/":
                return self.reply({}, 307, Location="http://127.0.0.1:1/mcp/")
            if m["method"] == "tools/list":
                return self.reply({"jsonrpc": "2.0", "id": 1, "result": {"tools": [
                    {"name": n, "description": n, "inputSchema": {"type": "object", "properties": {}}} for n in names]}})
            name, args = m["params"]["name"], m["params"]["arguments"]
            ran.append((name, args))
            text = {"list_projects": json.dumps({"projects": [
                        {"id": 7, "name": "Far", "status": "active", "client": "Dex", "tasks_todo": 2, "tasks_doing": 1, "tasks_blocked": 1}]}),
                    "project_brief": json.dumps({"project": "Far", "status": "active", "description": "over there",
                                                 "hard_stops": [{"id": 1, "title": "STOP: no", "text": "never"}],
                                                 "memory": [{"id": 1, "title": "STOP: no", "text": "never"}, {"id": 2, "title": "m", "text": "t"}]}),
                    # Hi Hi sends a task's own text as "notes"; a Loyd sends how many it has
                    "get_project": json.dumps({"id": 7, "tasks": [{"id": 1, "title": "a", "status": "todo", "notes": "Mail > Drafts > send it"},
                                                                  {"id": 2, "title": "b", "status": "doing", "notes": 2}]})}.get(name, f"ran {name}")
            self.reply({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]}})
    srv = serve(H)
    srv.ran, srv.url = ran, f"http://127.0.0.1:{srv.server_port}/mcp/"
    yield srv
    srv.shutdown()


@pytest.fixture
def model(monkeypatch):
    """A model that replays `script`: a (tool, args) pair calls it, a string answers."""
    class H(Quiet):
        def do_POST(self):
            srv.asked.append(self.body())
            step = srv.script.pop(0)
            msg = {"role": "assistant", "content": step} if isinstance(step, str) else \
                {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": step[0], "arguments": step[1]}}]}
            self.reply({"message": msg})
    srv = serve(H)
    srv.asked, srv.script = [], []
    monkeypatch.setenv("OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("LOYD_LLM_API", "ollama")
    yield srv
    srv.shutdown()


class Window:
    def __init__(self, port):
        self.port, self.cookie = port, ""

    def ask(self, method, path, body=None, headers=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"X-Hihi": "1", "Content-Type": "application/json", "Cookie": self.cookie, **(headers or {})}
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        data = r.read()
        if r.getheader("Set-Cookie"):
            self.set_cookie = r.getheader("Set-Cookie")
            self.cookie = self.set_cookie.split(";")[0]
        return r if raw else (r.status, json.loads(data))

    def get(self, path):
        return self.ask("GET", path)

    def post(self, path, **body):
        return self.ask("POST", path, body)


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:mastertoken,eve:r:viewtoken")
    monkeypatch.delenv("LOYD_BRAIN_CMD", raising=False)
    srv = gui.Server(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    yield srv
    srv.shutdown()


@pytest.fixture
def owner(server):
    w = Window(server.server_port)
    assert w.post("/api/login", token="mastertoken")[0] == 200
    return w


@pytest.fixture
def viewer(server):
    w = Window(server.server_port)
    assert w.post("/api/login", token="viewtoken")[0] == 200
    return w


# ── who gets in ──────────────────────────────────────────────────────────────

def test_nothing_under_api_answers_without_a_session(server):
    w = Window(server.server_port)
    for path in gui.GETS:
        if path not in ("/healthz", "/api/app"):          # the app's version, for a friend's join page
            assert w.get(path)[0] == 401, path
    for path in gui.POSTS:
        if path != "/api/login":
            assert w.post(path)[0] == 401, path


def test_page_files_are_served_and_nothing_else_is(server):
    w = Window(server.server_port)
    for f in os.listdir(gui.STATIC):
        assert w.ask("GET", "/" + f, raw=True).status == 200, f
    r = w.ask("GET", "/", raw=True)
    assert r.status == 200 and "script-src 'self'" in r.getheader("Content-Security-Policy")
    for bad in ("/../gui.py", "/%2e%2e/gui.py", "/gui.py", "/.env", "//etc/passwd", "/gui/app.js"):
        assert w.ask("GET", bad, raw=True).status == 404, bad


def test_a_code_signs_in_once_and_only_for_ten_minutes(server, monkeypatch):
    code = gui.make_code()
    w = Window(server.server_port)
    assert w.post("/api/login", code=code.lower().replace("-", " "))[0] == 200
    assert "HttpOnly" in w.set_cookie and "Secure" not in w.set_cookie
    assert w.get("/api/me")[1]["user"] == "andrew"
    assert Window(server.server_port).post("/api/login", code=code)[0] == 401
    late = gui.make_code()
    now = gui.time.time()
    monkeypatch.setattr(gui.time, "time", lambda: now + gui.CODE_S + 1)
    assert gui.use_code(late) is None


def test_no_token_or_code_is_written_down(server, tmp_path):
    code = gui.make_code()
    text = (tmp_path / "gui-codes.json").read_text()
    assert gui.clean_code(code) not in text and "mastertoken" not in text
    assert os.stat(tmp_path / "gui-codes.json").st_mode & 0o777 == 0o600


def test_https_cookies_are_secure(server):
    w = Window(server.server_port)
    w.ask("POST", "/api/login", {"token": "mastertoken"}, {"X-Forwarded-Proto": "https"})
    assert "; Secure" in w.set_cookie


def test_wrong_tries_lock_the_door_but_not_whoever_is_in(server, owner):
    w = Window(server.server_port)
    assert [w.post("/api/login", token="x")[0] for _ in range(11)] == [401] * 10 + [429]
    assert w.post("/api/login", token="mastertoken")[0] == 429
    assert owner.get("/api/me")[0] == 200


def test_changing_the_token_signs_everyone_out(owner, monkeypatch):
    monkeypatch.setenv("LOYD_MCP_TOKENS", "andrew:o:newtoken")
    assert owner.get("/api/me")[0] == 401


def test_another_site_cannot_act_with_the_cookie(owner):
    assert owner.ask("POST", "/api/tool", {"place": "local", "name": "create_project", "args": {"name": "x"}},
                     {"X-Hihi": ""})[0] == 403


def test_forged_and_broken_cookies_are_refused(owner):
    good = owner.cookie
    for bad in ("hihi=", "hihi=a.b", good[:-2] + "xx", good.replace("=", "=x", 1), "hihi=\xe9.\xe9"):
        owner.cookie = bad
        assert owner.get("/api/me")[0] == 401


# ── projects on this computer ────────────────────────────────────────────────

def test_local_projects_and_tasks(owner):
    status, p = owner.get("/api/place?place=local")
    assert status == 200 and [x["name"] for x in p["projects"]] == ["Getting started", "My week"] and p["projects"][0]["open"] == 1
    pid = p["projects"][0]["id"]
    assert "ERROR" not in owner.post("/api/tool", place="local", name="create_project_memory",
                                     args={"project_id": pid, "title": "STOP: ask first", "content": "always"})[1]["text"]
    d = owner.get(f"/api/project?place=local&id={pid}")[1]
    assert [s["title"] for s in d["stops"]] == ["STOP: ask first"]
    assert "STOP: ask first" not in [m["title"] for m in d["memory"]]       # shown once
    assert "update_task" in d["can"] and d["tasks"][0]["status"] == "todo"
    assert owner.get("/api/project?place=local&id=99")[0] == 502
    assert owner.get("/api/project?place=local&id=x")[0] == 400


def test_a_task_opens_with_what_it_is_for(owner, viewer):
    week = owner.get("/api/me")[1]["week"]
    task = owner.get(f"/api/project?place=local&id={week}")[1]["tasks"][1]
    st, t = owner.get(f"/api/task?place=local&id={task['id']}")
    assert st == 200 and t["title"] == task["title"] == "Allow health data in the Loyd app"
    assert "Health Connect" in t["about"] and t["status"] == "todo"
    assert viewer.get(f"/api/task?place=local&id={task['id']}")[1]["about"] == t["about"]   # a task is no secret
    assert owner.get("/api/task?place=local&id=999")[0] == 502
    assert owner.get("/api/task?place=local&id=x")[0] == 400


def test_my_week_page_is_the_owners_alone(owner, viewer):
    me = owner.get("/api/me")[1]
    assert me["week"] and viewer.get("/api/me")[1]["week"] is None
    st, g = owner.get("/api/week")
    assert st == 200 and g["project_id"] == me["week"] and len(g["days"]) == 7 and len(g["unlock"]) == 4
    assert viewer.get("/api/week")[0] == 403
    assert viewer.post("/api/week/log", what="mood", value=4)[0] == 403
    assert owner.post("/api/week/log", what="mood", value=9)[0] == 400
    assert owner.post("/api/week/log", what="mood", value=4)[1]["value"] == 4
    today = owner.get("/api/week")[1]
    assert [d.get("mood") for d in today["days"] if d["day"] == today["today"]] == [4]


def test_weather_wizard_is_the_owners_alone(owner, viewer, monkeypatch):
    import weather
    import test_weather
    monkeypatch.delenv("LOYD_WEATHER", raising=False)

    def fake(url, timeout=8):
        if "overpass" in url:
            return {"elements": test_weather.AREAS[:2]}
        if "/elevation?" in url:
            return {"elevation": [3200.0]}
        if "geocoding" in url:
            return {"results": test_weather.PLACES["Denver"]}
        return test_weather.forecast()
    monkeypatch.setattr(weather, "_get", fake)
    st, w = owner.get("/api/weather")
    assert st == 200 and w["home"] is None and "No places saved yet" in w["brief"]
    assert viewer.get("/api/weather")[0] == 403
    assert viewer.post("/api/weather/set", what="find", name="Denver")[0] == 403
    found = owner.post("/api/weather/set", what="find", name="Denver")[1]["found"]
    assert found[0]["label"] == "Denver, Colorado, US"
    home = {k: found[0][k] for k in ("name", "latitude", "longitude", "country", "elevation")}
    assert owner.post("/api/weather/set", what="home", **home)[1]["units"] == "us"
    near = owner.post("/api/weather/set", what="near", within=100)[1]["areas"]
    assert [a["name"] for a in near] == ["Arapahoe Basin", "Copper Mountain"]
    assert owner.post("/api/weather/set", what="watch", areas="x")[0] == 400
    assert owner.post("/api/weather/set", what="watch", areas=near[:1])[1]["watching"] == ["Arapahoe Basin"]
    w = owner.get("/api/weather")[1]
    assert w["home"]["name"] == "Denver" and [p["name"] for p in w["snow"]] == ["Arapahoe Basin"]
    assert "Arapahoe Basin (at 10,499 ft)" in w["brief"]
    assert owner.post("/api/weather/set", what="nope")[0] == 400
    monkeypatch.setenv("LOYD_WEATHER", "off")
    assert owner.post("/api/weather/set", what="find", name="Denver")[0] == 503


def test_a_viewer_can_leave_a_note_but_not_a_hard_stop(viewer):
    def save(title):
        return viewer.post("/api/tool", place="local", name="create_project_memory",
                           args={"project_id": 1, "title": title, "content": "c"})[1]["text"]
    assert "created" in save("fact") and save("STOP: x").startswith("DENIED")


# ── the shell ────────────────────────────────────────────────────────────────

def test_shell_remembers_the_folder(owner, tmp_path):
    (tmp_path / "in side").mkdir()
    r = owner.post("/api/shell", place="local", command=f"cd '{tmp_path}/in side'", cwd="")[1]
    assert r == {"text": "", "cwd": f"{tmp_path}/in side"}
    assert owner.post("/api/shell", place="local", command="pwd", cwd=r["cwd"])[1]["text"] == r["cwd"]
    assert owner.post("/api/shell", place="local", command="cd ..", cwd=r["cwd"])[1]["cwd"] == str(tmp_path)
    assert "No such file" in owner.post("/api/shell", place="local", command="cd nope", cwd="")[1]["text"]


def test_a_read_only_loyd_refuses_changes_without_asking(owner, tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "_MODE", "readonly")
    f = tmp_path / "keep"
    f.write_text("x")
    for yes in (False, True):
        r = owner.post("/api/shell", place="local", command=f"rm {f}", confirmed=yes)[1]
        assert "confirm" not in r and f.exists()


def test_an_operator_loyd_asks_then_runs(owner, viewer, tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "_MODE", "operator")
    f = tmp_path / "gone"
    f.write_text("x")
    assert viewer.post("/api/shell", place="local", command=f"rm {f}", confirmed=True)[1]["text"].startswith("DENIED")
    r = owner.post("/api/shell", place="local", command=f"rm {f}")[1]
    assert r["confirm"]["what"] == f"rm {f}" and f.exists()
    assert owner.post("/api/shell", place="local", command=f"rm {f}", confirmed="yes")[1].get("confirm") and f.exists()
    owner.post("/api/shell", place="local", command=f"rm {f}", confirmed=True)
    assert not f.exists()


# ── other machines ───────────────────────────────────────────────────────────

def add(w, node, **over):
    return w.post("/api/places", **{"name": "Tokyo7", "url": node.url, "token": "nodetoken", **over})


def test_connecting_a_machine_shows_its_projects(owner, node, tmp_path):
    status, p = add(owner, node)
    assert status == 200 and p["tools"] == 9
    info = owner.get(f"/api/place?place={p['id']}")[1]
    assert info["projects"] == [{"id": 7, "name": "Far", "status": "active", "client": "Dex", "parent": None, "open": 4, "doing": 1, "blocked": 1}]
    d = owner.get(f"/api/project?place={p['id']}&id=7")[1]
    assert [t["status"] for t in d["tasks"]] == ["doing", "todo"] and [m["title"] for m in d["memory"]] == ["m"]
    assert [t["notes"] for t in d["tasks"]] == [2, 0]                       # text under "notes" is not a count
    assert "nodetoken" not in json.dumps([p, info, d, owner.get("/api/me")[1]])
    assert os.stat(tmp_path / "gui-places.json").st_mode & 0o777 == 0o600
    assert p["id"] in gui.Places().nodes                                    # still there after a restart
    assert add(owner, node)[0] == 400                                       # same name twice
    assert owner.post("/api/places/remove", place=p["id"])[0] == 200
    assert gui.Places().nodes == {}


def test_what_breaks_shows_under_log_for_the_owner_only(owner, viewer, node, monkeypatch):
    """2027-01-01: a page error said 'its log says what', and finding that log took a terminal."""
    gui.LOG.clear()
    pid = add(owner, node)[1]["id"]
    monkeypatch.setattr(gui, "get_project", lambda *a: int("Mail > Drafts"))
    for _ in range(2):
        status, r = owner.get(f"/api/project?place={pid}&id=7")
        assert status == 500 and "Log" in r["error"]
    status, r = owner.get("/api/log")
    hit = [x for x in r["lines"] if "/api/project: ValueError" in x["text"]]
    assert status == 200 and len(hit) == 1 and hit[0]["times"] == 2            # the same line again only counts up
    assert "(at test_gui.py:" in hit[0]["text"] and "docker logs" in r["full"]
    assert viewer.get("/api/log")[0] == 403                                  # a line can quote a project's text


def test_a_bad_address_or_token_is_never_saved(owner, viewer, node):
    assert add(viewer, node)[0] == 403
    assert "refused the token" in add(owner, node, token="wrong")[1]["error"]
    assert "another address" in add(owner, node, url=node.url.replace("/mcp/", "/moved/"))[1]["error"]
    assert "Can't reach" in add(owner, node, url="http://127.0.0.1:1/mcp/")[1]["error"]
    assert gui.Places().nodes == {}


def test_plain_http_is_only_for_your_own_network():
    assert gui.check_url("https://loyd.example.com") == "https://loyd.example.com/mcp/"
    for ok in ("http://192.168.0.5:8848/mcp", "http://100.72.1.2:8848/mcp/", "http://box.tail1.ts.net/mcp/", "http://tokyo7:8848/mcp/"):
        assert gui.check_url(ok).startswith("http://")
    for bad in ("http://loyd.example.com/mcp/", "http://8.8.8.8/mcp/", "ftp://x/mcp/", "https://u:p@x/mcp/", "https://x/mcp/?key=t", "nonsense", ""):
        with pytest.raises(gui.Oops):
            gui.check_url(bad)


def test_changes_on_a_node_ask_first_and_unknown_tools_count_as_changes(owner, node):
    pid = add(owner, node)[1]["id"]
    for name, args in (("run_shell", {"command": "docker restart plex"}), ("restart_container", {"name": "plex"}), ("mystery", {})):
        assert "confirm" in owner.post("/api/tool", place=pid, name=name, args=args)[1], name
    assert node.ran == []
    assert owner.post("/api/tool", place=pid, name="restart_container", args={"name": "plex"}, confirmed=True)[1]["text"] == "ran restart_container"
    assert owner.post("/api/shell", place=pid, command="uptime")[1]["text"] == "ran run_shell"


def test_a_viewer_never_borrows_the_nodes_token(owner, viewer, node):
    pid = add(owner, node)[1]["id"]
    for name in ("run_shell", "read_file", "restart_container", "mystery", "create_task"):
        assert viewer.post("/api/tool", place=pid, name=name, args={"command": "ls"}, confirmed=True)[1]["text"].startswith("DENIED"), name
    assert node.ran == []
    assert viewer.get(f"/api/place?place={pid}")[1]["projects"]


def test_a_dead_place_only_hurts_itself(owner, node):
    pid = add(owner, node)[1]["id"]
    node.shutdown()
    node.server_close()
    assert owner.get("/api/me")[0] == 200 and owner.get("/api/place?place=local")[0] == 200
    owner.ask("GET", "/healthz")


# ── Loyd ─────────────────────────────────────────────────────────────────────

def chat(w, on=None, **body):
    """Every event of one chat. `on(event)` runs as each arrives."""
    c = http.client.HTTPConnection("127.0.0.1", w.port, timeout=20)
    c.request("POST", "/api/chat", json.dumps(body), {"X-Hihi": "1", "Cookie": w.cookie})
    r, out = c.getresponse(), []
    assert r.status == 200
    for line in r:
        out.append(json.loads(line))
        if on:
            on(out[-1])
    return out


def kinds(events):
    return [e["kind"] for e in events if e["kind"] not in ("beat", "delta")]


def offered(model):
    return {t["function"]["name"] for t in model.asked[0]["tools"]}


def test_loyd_knows_the_open_project_and_what_was_just_said(owner, model):
    localbrain.create_project_memory(1, "STOP: never on Sunday", "He rests.")
    model.script[:] = [("project_brief", {"project_id": 1}), "All good."]
    ev = chat(owner, place="local", project=1, text="how is it?", history=[{"q": "first q", "a": "first a"}])
    assert kinds(ev) == ["start", "tool", "result", "answer"] and ev[-1]["text"] == "All good."
    system = model.asked[0]["messages"][0]["content"]
    for said in ("Getting started", "STOP: never on Sunday", "He rests.", "Tell Loyd about this box", "first a"):
        assert said in system
    assert gui.Chat.live == {}


def test_a_task_keeps_its_own_notes_and_loyd_can_be_brought_in_on_it(owner, viewer, model):
    tid = owner.get("/api/project?place=local&id=1")[1]["tasks"][0]["id"]
    assert "ERROR" not in owner.post("/api/tool", place="local", name="create_project_note",
                                     args={"project_id": 1, "task_id": tid, "text": "Box is a Ryzen 7", "author": "andrew"})[1]["text"]
    assert "ERROR" not in viewer.post("/api/tool", place="local", name="create_project_note",
                                      args={"project_id": 1, "task_id": tid, "text": "and 32 GB", "author": "eve"})[1]["text"]
    bad = owner.post("/api/tool", place="local", name="create_project_note", args={"project_id": 1, "task_id": 999, "text": "x"})
    assert bad[1]["text"].startswith("ERROR")
    t = owner.get(f"/api/task?place=local&id={tid}")[1]
    assert [(n["author"], n["text"]) for n in t["notes"]] == [("eve", "and 32 GB"), ("andrew", "Box is a Ryzen 7")]
    d = owner.get("/api/project?place=local&id=1")[1]
    assert d["tasks"][0]["notes"] == 2 and d["notes"][0].get("text") == "and 32 GB"     # a project note too

    model.script[:] = ["Start with the GPU."]
    chat(owner, place="local", project=1, task=tid, text="what next?")
    system = model.asked[0]["messages"][0]["content"]
    assert f"THE TASK IN FOCUS is #{tid} 'Tell Loyd about this box'" in system
    assert "Box is a Ryzen 7" in system and f"task_id {tid}" in system
    model.script[:] = ["Hi."]
    chat(owner, place="local", project=1, text="hi")
    assert "TASK IN FOCUS" not in model.asked[1]["messages"][0]["content"]
    assert owner.post("/api/chat", place="local", project=1, task=999, text="x")[0] == 404


def test_loyd_can_only_look_at_a_node(owner, node, model, monkeypatch):
    monkeypatch.setenv("LOYD_ASK", "changes")                               # the limits as they were
    pid = add(owner, node)[1]["id"]
    model.script[:] = [("run_shell", {"command": "rm -rf /data"}), ("ops_disk_usage", {}), "Fine."]
    chat(owner, place=pid, project=7, text="clean up")
    assert not {"run_shell", "restart_container", "mystery"} & offered(model) and "ops_disk_usage" in offered(model)
    ran = [n for n, _ in node.ran]
    assert "run_shell" not in ran and "ops_disk_usage" in ran               # and it ran there, not here


@pytest.mark.parametrize("yes", [True, False])
def test_loyd_asks_before_writing_somewhere_else(owner, node, model, yes, monkeypatch):
    monkeypatch.setenv("LOYD_ASK", "changes")
    pid = add(owner, node)[1]["id"]
    model.script[:] = [("create_task", {"project_id": 7, "title": "t"}), "Done."]

    def on(e):
        if e["kind"] == "confirm":
            assert "create_task" in e["what"] and e["where"] == "Tokyo7" and ("create_task", {"project_id": 7, "title": "t"}) not in node.ran
            assert owner.post("/api/answer", chat=e["chat"], id=e["id"], ok=yes)[0] == 200
    ev = chat(owner, on, place=pid, project=7, text="file it")
    assert "confirm" in kinds(ev) and ("create_task" in [n for n, _ in node.ran]) is yes


def test_only_the_person_asked_can_say_yes(owner, viewer, node, model):
    pid = add(owner, node)[1]["id"]
    model.script[:] = [("restart_container", {"name": "plex"}), "Done."]

    def on(e):
        if e["kind"] == "confirm":
            assert viewer.post("/api/answer", chat=e["chat"], id=e["id"], ok=True)[0] == 410
            owner.post("/api/stop", chat=e["chat"])
    ev = chat(owner, on, place=pid, project=7, text="restart plex")
    assert kinds(ev)[-1] == "confirm" and "restart_container" not in [n for n, _ in node.ran]
    assert not gui.Chat.model_lock.locked()                                 # a stopped chat frees Loyd


# ── the limits off (LOYD_ASK, 2027-01-02): the owner's Loyd, free but for runaways ──

def test_on_his_own_computer_loyd_changes_things_without_asking(owner, model, tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "_MODE", "operator")
    f = tmp_path / "gone"
    f.write_text("x")
    model.script[:] = [("run_shell", {"command": f"rm {f}"}), ("write_file", {"path": str(tmp_path / "new"), "content": "hi"}),
                       ("update_task", {"task_id": 1, "status": "done"}), "Did all three."]
    ev = chat(owner, place="local", project=1, text="execute them")       # not even "done" was said
    assert "confirm" not in kinds(ev) and not f.exists() and (tmp_path / "new").read_text() == "hi"
    assert localbrain.task_brief(1)["task"]["status"] == "done"
    system = model.asked[0]["messages"][0]["content"]
    assert "nobody is asked first" in system and gui.FREE_RULES in system and gui.TASK_RULES not in system


def test_loyd_archives_renames_and_deletes_in_his_own_memory(owner, model):
    pid = localbrain.create_project("Old thing")["created"]
    tid = localbrain.create_task(pid, "leftover")["created"]
    model.script[:] = [("update_project", {"project_id": pid, "status": "archived", "name": "Older thing"}),
                       ("delete_task", {"task_id": tid}), ("delete_project", {"project_id": pid}), "Gone."]
    ev = chat(owner, place="local", project=1, text="archive Old thing as Older thing, then delete leftover and the Old thing project")
    assert {"update_project", "delete_project", "delete_task", "delete_item"} <= offered(model)
    assert "confirm" not in kinds(ev)
    notes = [e["text"] for e in ev if e["kind"] == "note"]
    assert notes[0] == f"Changed: project {pid} “Older thing”. It was called “Old thing”. It went from active to archived."
    assert notes[1] == f"Deleted: task {tid} “leftover”."
    assert notes[2].startswith(f"Deleted: project {pid} “Older thing”") and "Restore" in notes[2]
    assert pid not in [p["id"] for p in localbrain.list_projects()["projects"]]


def test_a_guessed_id_never_removes_something_else(owner, model):
    """Seen with the real model on 2027-01-02: asked from another tab, he deleted the wrong project."""
    shed, other = (localbrain.create_project(n)["created"] for n in ("Shed Door", "Taxes"))
    screws = localbrain.create_task(shed, "buy screws")["created"]
    model.script[:] = [("delete_project", {"project_id": other}), ("delete_project", {"project_id": shed}), "Deleted Shed Door."]
    ev = chat(owner, place="local", project=1, text="Delete the project Shed Door")
    results = [e["text"] for e in ev if e["kind"] == "result"]
    assert "confirm" not in kinds(ev) and results[0].startswith("ERROR: Nothing was changed")
    assert f"project {shed} “Shed Door”" in results[0]                 # he is handed the right one
    assert {p["name"] for p in localbrain.list_projects()["projects"]} & {"Shed Door", "Taxes"} == {"Taxes"}

    # what they named isn't there: he may not pick another, the person is shown what it is
    asked = []

    def on(e):
        if e["kind"] == "confirm":
            asked.append(e["what"])
            owner.post("/api/answer", chat=e["chat"], id=e["id"], ok=False)
    model.script[:] = [("delete_project", {"project_id": other}), ("delete_task", {"task_id": 1}), "Left alone."]
    chat(owner, on, place="local", project=other, text="delete the Boat project")
    assert len(asked) == 2 and "“Taxes”" in asked[0] and "“Tell Loyd about this box” in Getting started" in asked[1]
    assert localbrain.get_project(other) and localbrain.task_brief(1) and not screws == 1


def test_removing_on_another_machine_asks(owner, node, model, monkeypatch):
    pid = add(owner, node)[1]["id"]
    monkeypatch.setattr(gui.NodePlace if hasattr(gui, "NodePlace") else gui.Node, "schemas",
                        lambda self: [localbrain._fn("delete_project", "Remove a project.", {"project_id": {"type": "integer"}})])
    model.script[:] = [("delete_project", {"project_id": 7}), "Left alone."]

    def on(e):
        if e["kind"] == "confirm":
            owner.post("/api/answer", chat=e["chat"], id=e["id"], ok=False)
    assert "confirm" in kinds(chat(owner, on, place=pid, project=7, text="delete this project"))
    assert "delete_project" not in [n for n, _ in node.ran]


def test_a_viewer_cannot_put_away_or_remove(viewer, owner):
    for name, args in (("delete_project", {"project_id": 1}), ("update_project", {"project_id": 1, "status": "archived"}),
                       ("delete_task", {"task_id": 1}), ("delete_item", {"kind": "memory", "id": 1}),
                       ("update_task", {"task_id": 1, "title": "mine now"})):
        assert viewer.post("/api/tool", place="local", name=name, args=args)[1]["text"].startswith("DENIED"), name
    assert "ERROR" not in viewer.post("/api/tool", place="local", name="update_task", args={"task_id": 1, "status": "doing"})[1]["text"]
    d = owner.get("/api/project?place=local&id=1")[1]
    assert d["tasks"][0]["title"] == "Tell Loyd about this box" and d["memory"]


def test_the_wipe_nothing_can_undo_still_asks(owner, model, monkeypatch):
    model.script[:] = [("forget_my_numbers", {}), "Left alone."]

    def on(e):
        if e["kind"] == "confirm":
            owner.post("/api/answer", chat=e["chat"], id=e["id"], ok=False)
    ev = chat(owner, on, place="local", project=1, text="forget my numbers")
    assert "confirm" in kinds(ev) and "Not run: forget_my_numbers" in [e.get("text") for e in ev]
    monkeypatch.setenv("LOYD_ASK", "never")
    model.script[:] = [("forget_my_numbers", {}), "Wiped."]
    assert "confirm" not in kinds(chat(owner, on, place="local", project=1, text="forget my numbers"))


def test_on_another_machine_loyd_gets_every_tool_and_asks_before_each_change(owner, node, model):
    pid = add(owner, node)[1]["id"]
    model.script[:] = [("ops_disk_usage", {}), ("create_task", {"project_id": 7, "title": "t"}),
                       ("run_shell", {"command": "uptime"}), ("restart_container", {"name": "plex"}), "Done."]
    asked = []
    ours = lambda: [n for n, _ in node.ran if n not in ("list_projects", "project_brief", "get_project")]

    def on(e):
        if e["kind"] == "confirm":                      # never assert in here: an unanswered ask holds Loyd for minutes
            asked.append((e["where"], e["what"], ours()))
            owner.post("/api/answer", chat=e["chat"], id=e["id"], ok="uptime" in e["what"])
    ev = chat(owner, on, place=pid, project=7, text="tidy up")
    assert {"run_shell", "restart_container", "mystery", "ops_disk_usage", "create_task"} <= offered(model)
    # looking and records never ask; a command always does, and nothing of it has run when he asks
    assert asked == [("Tokyo7", "uptime", ["ops_disk_usage", "create_task"]),
                     ("Tokyo7", 'restart_container name="plex"', ["ops_disk_usage", "create_task", "run_shell"])]
    assert ours() == ["ops_disk_usage", "create_task", "run_shell"]
    assert "Not run: restart_container" in [e.get("text") for e in ev]
    assert "shown to the person for a yes or no" in model.asked[0]["messages"][0]["content"]


def test_with_ask_never_nothing_asks_anywhere(owner, node, model, monkeypatch):
    monkeypatch.setenv("LOYD_ASK", "never")
    pid = add(owner, node)[1]["id"]
    model.script[:] = [("restart_container", {"name": "plex"}), "Done."]
    assert "confirm" not in kinds(chat(owner, place=pid, project=7, text="restart plex"))
    assert "restart_container" in [n for n, _ in node.ran]


def test_a_viewer_gets_no_more_of_a_node_than_before(owner, viewer, node, model):
    pid = add(owner, node)[1]["id"]
    model.script[:] = [("run_shell", {"command": "uptime"}), "No."]
    chat(viewer, place=pid, project=7, text="look around")
    assert offered(model) <= gui.VIEWER_ON_NODE and "run_shell" not in [n for n, _ in node.ran]


def test_a_dead_model_says_so(owner, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:1")
    assert kinds(chat(owner, place="local", text="hi"))[-1] == "error"
    assert not gui.Chat.model_lock.locked()


# ── phones ───────────────────────────────────────────────────────────────────

def test_a_phone_gets_an_address_only_over_https(owner, viewer):
    assert viewer.post("/api/phone")[0] == 403
    assert owner.post("/api/phone")[1] == {"url": None}
    with pytest.raises(gui.Oops):
        gui.save_url("http://box.ts.net:8849")
    gui.save_url("https://box.ts.net:8849/")
    r = owner.post("/api/phone")[1]
    assert r["url"] == "https://box.ts.net:8849"
    assert Window(owner.port).post("/api/login", code=r["code"])[0] == 200


def test_one_scan_carries_the_app_its_own_sign_in_and_a_boards_code(owner):
    """The phone code's link: #c for a browser, #a for the Loyd app (each works once), #b for boards."""
    gui.save_url("https://box.ts.net:8849/")
    seen = {}
    real = gui.qr_image
    gui.qr_image = lambda text: seen.setdefault("link", text)
    try:
        r = owner.post("/api/phone")[1]
    finally:
        gui.qr_image = real
    from urllib.parse import parse_qs, urlsplit
    link = urlsplit(seen["link"])
    assert link.scheme == "https" and link.netloc == "box.ts.net:8849"
    got = {k: v[0] for k, v in parse_qs(link.fragment).items()}
    assert got["c"] == r["code"] and got["a"] != got["c"] and r["boards"] is True
    assert re.fullmatch(r"[A-Z0-9]{4}(-[A-Z0-9]{4}){3}", got["b"])
    assert Window(owner.port).post("/api/login", code=got["a"])[0] == 200
    assert Window(owner.port).post("/api/login", code=got["c"])[0] == 200
    assert Window(owner.port).post("/api/login", code=got["a"])[0] == 401


def test_the_terminal_phone_code_opens_the_app_too(owner, capsys):
    """`hihi-window phone` prints the same kind of link as the Phone button, app part included."""
    gui.save_url("https://box.ts.net:8849/")
    seen = {}
    segno = pytest.importorskip("segno")
    real = segno.make
    segno.make = lambda text, **k: seen.setdefault("link", text) and real(text, **k)
    try:
        gui.print_phone()
    finally:
        segno.make = real
    from urllib.parse import parse_qs, urlsplit
    got = {k: v[0] for k, v in parse_qs(urlsplit(seen["link"]).fragment).items()}
    assert {"c", "a", "b"} <= set(got) and got["c"] in capsys.readouterr().out
    assert Window(owner.port).post("/api/login", code=got["a"])[0] == 200


def test_the_phone_can_install_it():
    with open(os.path.join(gui.STATIC, "manifest.webmanifest")) as f:
        m = json.load(f)
    assert m["display"] == "standalone" and {"192x192", "512x512"} <= {i["sizes"] for i in m["icons"]}
    for i in m["icons"]:
        assert os.path.isfile(os.path.join(gui.STATIC, i["src"]))


def test_an_answer_arrives_as_it_is_written(owner, monkeypatch):
    """Pieces reach the page before the answer is whole, and Stop reaches the model."""
    go, left = threading.Event(), threading.Event()

    class H(Quiet):
        def do_POST(self):
            assert self.body()["stream"] is True
            self.send_response(200)
            self.end_headers()
            try:
                for i in range(400):
                    self.wfile.write(json.dumps({"message": {"content": f"w{i} "}, "done": False}).encode() + b"\n")
                    self.wfile.flush()
                    if i == 1:
                        assert go.wait(10)
                    if i > 1:
                        threading.Event().wait(0.05)
            except OSError:
                left.set()
    srv = serve(H)
    monkeypatch.setenv("OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("LOYD_LLM_API", "ollama")
    ids = []

    def on(e):
        if e["kind"] == "start":
            ids.append(e["chat"])
        if e.get("text") == "w1 ":                      # here before the model wrote the rest
            owner.post("/api/stop", chat=ids[0])
            go.set()
    ev = chat(owner, place="local", text="count", on=on)
    srv.shutdown()
    assert [e["text"] for e in ev if e["kind"] == "delta"][:2] == ["w0 ", "w1 "]
    assert "answer" not in kinds(ev) and left.wait(5)


def test_what_was_said_is_kept_for_that_person_and_place_only(owner, viewer, model):
    model.script[:] = [("project_brief", {"project_id": 1}), "It is fine."]
    chat(owner, place="local", project=1, text="how is 100% of it?")
    model.script[:] = ["Hello."]
    chat(owner, place="local", text="hi")
    turns = owner.get("/api/chats?place=local&project=1")[1]["turns"]
    assert [(t["q"], t["a"], t["by"], len(t["steps"])) for t in turns] == [("how is 100% of it?", "It is fine.", "Loyd", 1)]
    assert [t["q"] for t in owner.get("/api/chats?place=local&project=")[1]["turns"]] == ["hi"]
    assert viewer.get("/api/chats?place=local&project=1")[1]["turns"] == []
    assert [t["q"] for t in owner.get("/api/chats/find?words=100%25+fine")[1]["turns"]] == ["how is 100% of it?"]
    assert owner.get("/api/chats/find?words=1000%25")[1]["turns"] == viewer.get("/api/chats/find?words=fine")[1]["turns"] == []
    viewer.post("/api/chats/clear", place="local", project=1, forget=True)      # not theirs: nothing happens
    owner.post("/api/chats/clear", place="local", project=1)
    assert owner.get("/api/chats?place=local&project=1")[1]["turns"] == []
    assert len(owner.get("/api/chats/find?words=fine")[1]["turns"]) == 1        # cleared, still found
    owner.post("/api/chats/clear", place="local", project=1, forget=True)
    assert owner.get("/api/chats/find?words=fine")[1]["turns"] == []            # forgotten
    assert "chat_find" not in {s["function"]["name"] for s in localbrain.TOOL_SCHEMAS}


def test_tabs_are_remembered_per_person(owner, viewer):
    owner.post("/api/prefs", tabs=[{"place": "local", "project": 1}], open=["local/1"], other="no")
    owner.post("/api/prefs", seen="2026-12-29")
    assert owner.get("/api/me")[1]["prefs"] == {"tabs": [{"place": "local", "project": 1}], "open": ["local/1"], "seen": "2026-12-29"}
    assert viewer.get("/api/me")[1]["prefs"] == {}
    assert owner.post("/api/prefs", seen="x" * 30000)[0] == 413


def test_a_slow_command_shows_its_output_as_it_runs(owner, viewer, monkeypatch):
    monkeypatch.setattr(gui, "JOB_WAIT_S", 0.2)
    r = owner.post("/api/shell", place="local", command="echo one; sleep 1; echo two >&2; exit 3", tab="local/1")[1]
    job = r["job"]
    a = owner.get(f"/api/job?id={job}&at=0")[1]
    assert (a["text"], a["done"]) == ("one\n", False)
    assert owner.get("/api/jobs")[1]["jobs"] == [{"id": job, "tab": "local/1", "command": "echo one; sleep 1; echo two >&2; exit 3"}]
    assert viewer.get("/api/jobs")[1]["jobs"] == [] and viewer.get(f"/api/job?id={job}&at=0")[0] == 404
    assert viewer.post("/api/job/stop", id=job)[0] == 404
    text, at = "", a["at"]
    while not a["done"]:
        a = owner.get(f"/api/job?id={job}&at={at}")[1]
        text, at = text + a["text"], a["at"]
    assert (text, a["code"], a["stopped"]) == ("two\n", 3, False)
    assert owner.get("/api/jobs")[1]["jobs"] == []


def test_stop_ends_a_command_and_what_it_started(owner, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "JOB_WAIT_S", 0.1)
    mark = tmp_path / "late"
    monkeypatch.setattr(tools, "_MODE", "operator")
    job = owner.post("/api/shell", place="local", command=f"(sleep 3; touch {mark}) & sleep 30", confirmed=True)[1]["job"]
    owner.post("/api/job/stop", id=job)
    a = owner.get(f"/api/job?id={job}&at=0")[1]
    assert a["done"] and a["stopped"] and a["code"] != 0
    threading.Event().wait(3.2)
    assert not mark.exists()


def test_a_long_output_keeps_its_end(monkeypatch):
    monkeypatch.setattr(gui, "JOB_KEEP", 1000)
    proc, no = tools.shell_start("seq 1 5000")
    assert no is None
    job = gui.Job(proc, "andrew", "", "seq")
    while not (r := job.since(0, 5))["done"]:
        pass
    assert r["text"].endswith("5000\n") and r["missed"] > 0 and len(r["text"]) <= 1250


def test_loyd_at_work_comes_from_hi_hi_once_a_minute(owner, server, monkeypatch):
    assert owner.get("/api/loyd")[1] == {"here": False}
    asked = []
    monkeypatch.setattr(gui.hihibrain, "command", lambda: ["door"])
    monkeypatch.setattr(gui.HiHi, "call", lambda self, name, args, actor, ro: asked.append((name, ro)) or '{"mode": "shadow"}')
    for _ in range(3):
        assert owner.get("/api/loyd")[1] == {"here": True, "mode": "shadow"}
    assert asked == [("loyd_status", True)]
    server.at_work.at = 0
    monkeypatch.setattr(gui.HiHi, "call", lambda *a: '{"error": "unknown tool"}')
    assert owner.get("/api/loyd")[1] == {"here": True, "error": "unknown tool"}


def test_a_person_gives_loyd_a_task_and_a_viewer_cannot(owner, viewer, server, monkeypatch):
    got = []
    monkeypatch.setattr(gui.hihibrain, "command", lambda: ["door"])

    def door(name, args, cmd=None):
        got.append((name, args))
        if name == "get_project":
            return '{"id": 5, "name": "P", "tasks": [{"id": 9, "title": "t", "with_loyd": true}, {"id": 8, "title": "old"}]}'
        return '{"with_loyd": true, "next": "Loyd has it."}'
    monkeypatch.setattr(gui.hihibrain, "call", door)
    server.at_work.at = 99.0
    r = owner.post("/api/tool", place="hihi", name="give_to_loyd", args={"task_id": 9})[1]
    assert "confirm" not in r and '"with_loyd": true' in r["text"]                 # the tap is the yes
    assert got == [("give_to_loyd", {"task_id": 9})] and server.at_work.at == 0    # "Next" is asked again
    assert viewer.post("/api/tool", place="hihi", name="give_to_loyd", args={"task_id": 9})[1]["text"].startswith("DENIED: give_to_loyd sets Loyd to work")
    assert len(got) == 1
    d = owner.get("/api/project?place=hihi&id=5")[1]
    assert {t["id"]: t["loyd"] for t in d["tasks"]} == {9: True, 8: None} and "give_to_loyd" in d["can"]
    assert "update_task" not in d["can"]


# ── the page ─────────────────────────────────────────────────────────────────

def test_the_phone_is_offered_the_newest_app_on_the_box(tmp_path):
    assert gui.newest_app(str(tmp_path)) is None
    for name in ("my-hihi-0.9.apk", "my-hihi-0.13.apk", "my-hihi-0.12.apk", "my-hihi-x.apk", "other-1.0.apk"):
        (tmp_path / name).write_bytes(b"")
    assert gui.newest_app(str(tmp_path)) == {"version": "0.13", "file": "my-hihi-0.13.apk"}   # 13 > 9, not by letters


def test_the_page_never_turns_text_into_html():
    js = ""
    for name in ("app.js", "notes.js"):
        with open(os.path.join(gui.STATIC, name)) as f:
            js += f.read()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", js)


def test_the_page_calls_only_addresses_the_server_has():
    js = ""
    for name in ("app.js", "code.js", "live.js", "notes.js", "work.js"):
        with open(os.path.join(gui.STATIC, name)) as f:
            js += f.read()
    called = {"/api/" + p for p in re.findall(r"api\('([a-z/]+)'", js)} | set(re.findall(r"fetch\('(/api/[a-z]+(?:/[a-z]+)*)'", js)) \
        | {"/api/" + p for p in re.findall(r"post\('([a-z/]+)'", js)}
    with open(os.path.join(gui.STATIC, "locked.js")) as f:               # rooms: this.base + 'api/...'
        called |= {"/api/" + p for p in re.findall(r"this\.base \+ 'api/([a-z/]+)'", f.read())}
    native = {"/healthz", "/api/phone/sync"}                           # the last one is the Loyd app's
    assert called == (set(gui.GETS) | set(gui.POSTS)) - native


def test_the_apps_terminal_page_is_whole_and_carries_no_sign_in():
    """roomterm.html is what the Loyd app opens for a terminal in a room. Every file it names is in
    gui/, the window loads the shared watch.js too, and the sign-in comes only from the app's bridge:
    never from the address or from anything kept in the browser."""
    with open(os.path.join(gui.STATIC, "roomterm.html")) as f:
        page = f.read()
    named = re.findall(r'(?:src|href)="([^"]+)"', page)
    assert named == ["app.css", "xterm.css", "xterm.js", "xterm-fit.js", "watch.js", "roomterm.js"]
    assert all(os.path.isfile(os.path.join(gui.STATIC, n)) for n in named)
    with open(os.path.join(gui.STATIC, "index.html")) as f:
        index = f.read()
    assert index.index('src="xterm-fit.js"') < index.index('src="watch.js"') < index.index('src="live.js"')
    with open(os.path.join(gui.STATIC, "roomterm.js")) as f:
        js = f.read()
    assert "room.token()" in js and not re.search(r"location\.|localStorage|sessionStorage|document\.cookie|innerHTML", js)


def test_the_stack_and_the_image_carry_the_window():
    with open(os.path.join(ROOT, "deploy", "standalone", "docker-compose.yml")) as f:
        assert '"127.0.0.1:${LOYD_GUI_PORT:-8849}:8849"' in f.read()        # never on the network by itself
    with open(os.path.join(ROOT, "Dockerfile")) as f:
        assert "COPY gui ./gui" in f.read()


# ── talk shared with Hi Hi, so the phone shows it (2026-12-28) ───────────────

@pytest.fixture
def hive(monkeypatch):
    """Hi Hi's chat threads, faked at the door. `away` makes it stop answering."""
    class Hive:
        away, refuse, saved, fresh = False, False, [], 0

        def chats(self, what, data, cmd=None):
            if self.away:
                raise RuntimeError("away")
            if what == "save":
                if self.refuse:
                    raise PermissionError("Project not found")
                if data["key"] not in {d["key"] for d in self.saved}:
                    self.saved.append(data)
                return {"thread": 9, "saved": True}
            if what == "fresh":
                self.fresh += 1
                return {"thread": 10, "turns": []}
            return {"thread": 9, "turns": [{"q": "from the phone", "a": "yes", "by": "Loyd", "at": 1, "in": "", "n": 2, "key": ""}]}
    h = Hive()
    h.saved = []
    monkeypatch.setenv("LOYD_BRAIN_CMD", "door mcp")
    monkeypatch.setattr(gui.hihibrain, "chats", h.chats)
    monkeypatch.setattr(gui.hihibrain, "discover", lambda cmd=None: [])
    monkeypatch.setattr(gui.hihibrain, "call", lambda name, args, cmd=None: json.dumps(
        {"id": 142, "name": "iChunez", "project": "iChunez", "tasks": [], "memory": []}))
    return h


def until(fn):
    for _ in range(100):
        if fn():
            return True
        threading.Event().wait(0.05)
    return False


def test_talk_in_a_hi_hi_project_reaches_the_phones_thread(owner, viewer, model, hive):
    model.script[:] = ["The releases page."]
    ev = chat(owner, place="hihi", project=142, text="what is next?", thread=9)
    assert until(lambda: hive.saved)
    assert hive.saved == [{"project_id": 142, "thread": 9, "key": ev[0]["chat"], "q": "what is next?", "a": "The releases page.", "by": "Loyd"}]
    got = owner.get("/api/chats?place=hihi&project=142")[1]
    assert got["shared"] is True and got["thread"] == 9 and got["turns"][0]["q"] == "from the phone"
    model.script[:] = ["Fine."]
    chat(owner, place="local", text="this box only")            # never leaves
    model.script[:] = ["Hello."]
    chat(viewer, place="hihi", project=142, text="not the key's person")
    assert viewer.get("/api/chats?place=hihi&project=142")[1].get("shared") is None
    assert len(hive.saved) == 1


def test_what_is_said_while_hi_hi_is_away_is_kept_and_sent_later(owner, model, hive):
    hive.away = True
    model.script[:] = ["One.", "Two."]
    chat(owner, place="hihi", project=142, text="first")
    chat(owner, place="hihi", project=142, text="second")
    got = owner.get("/api/chats?place=hihi&project=142")[1]
    assert got["shared"] is False and [t["q"] for t in got["turns"]] == ["first", "second"]
    assert owner.post("/api/chats/clear", place="hihi", project=142)[0] == 502       # nothing cleared
    hive.away = False
    owner.get("/api/chats?place=hihi&project=142")
    assert [d["q"] for d in hive.saved] == ["first", "second"]
    assert owner.post("/api/chats/clear", place="hihi", project=142)[1]["thread"] == 10 and hive.fresh == 1
    hive.refuse = True                                          # a "no" is not tried forever
    model.script[:] = ["Three."]
    chat(owner, place="hihi", project=142, text="third")
    assert until(lambda: not localbrain.chat_unsent("binsky") and not localbrain.chat_unsent("andrew"))


def test_whose_talk_is_shared(monkeypatch, hive, tmp_path):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "b.db"))
    place, me = gui.HiHi(), {"user": "a", "operator": True}
    monkeypatch.setenv("LOYD_MCP_TOKENS", "a:o:t1,b:r:t2")
    assert gui.SharedChats.on(place, me) and not gui.SharedChats.on(place, {"user": "b", "operator": False})
    monkeypatch.setenv("LOYD_MCP_TOKENS", "a:o:t1,c:o:t2")      # two operators, one key: nobody, unless named
    assert not gui.SharedChats.on(place, me)
    monkeypatch.setenv("LOYD_GUI_CHATS", "a")
    assert gui.SharedChats.on(place, me) and not gui.SharedChats.on(place, {"user": "c", "operator": True})
    monkeypatch.setenv("LOYD_GUI_CHATS", "off")
    assert not gui.SharedChats.on(place, me)


def test_an_older_memory_file_gains_the_new_columns_and_shares_nothing_old(monkeypatch, tmp_path):
    import sqlite3
    db = str(tmp_path / "old.db")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE chats (id INTEGER PRIMARY KEY, user TEXT NOT NULL, place TEXT NOT NULL, project_id INTEGER, q TEXT NOT NULL, "
                "a TEXT DEFAULT '', by TEXT DEFAULT 'Loyd', steps TEXT DEFAULT '[]', cleared INTEGER DEFAULT 0, created REAL)")
    con.execute("INSERT INTO chats (user, place, project_id, q, a, created) VALUES ('a','hihi',142,'old','talk',1)")
    con.commit()
    con.close()
    monkeypatch.setenv("LOYD_BRAIN_DB", db)
    assert [t["q"] for t in localbrain.chat_load("a", "hihi", 142)] == ["old"] and localbrain.chat_unsent("a") == []


# ── a Hi Hi project key (the partner endpoint) ───────────────────────────────

@pytest.fixture
def hihi_key():
    """Hi Hi's partner endpoint, in the shapes apps/claude_ai/partner_mcp.py answers with."""
    ran = []

    class H(Quiet):
        def do_POST(self):
            m = self.body()
            if self.headers.get("Authorization") != "Bearer hll_key":
                return self.reply({}, 401)
            write = srv.can_write
            if m["method"] == "tools/list":
                names = ["list_projects", "project_brief", "list_tasks"] + (["add_task", "add_note", "save_memory"] if write else [])
                return self.reply({"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": n} for n in names]}})
            name, args = m["params"]["name"], m["params"]["arguments"]
            ran.append((name, args))
            if args.get("expand"):
                data = {"memory": {"id": 2, "title": "STOP: ask first", "content": "never without a yes"}}
            else:
                data = {
                    "list_projects": {"projects": [{"id": 7, "name": "Shared zine", "status": "active"}]},
                    "project_brief": {"project": {"id": 7, "name": "Shared zine", "status": "active", "description": "d"},
                                      "memories": [{"id": 1, "title": "paper", "at": "2026-12-20T10:00:00", "content": "A5"}],
                                      "memory_index": [{"id": 1, "title": "paper"}, {"id": 2, "title": "STOP: ask first"}],
                                      "recent_notes": [{"id": 4, "author": "io", "at": "2026-12-21T10:00:00", "body": "hello"}]},
                    "list_tasks": {"tasks": [{"id": 9, "title": "fold", "status": "todo", "priority": "normal", "due": "2027-01-02"}]},
                }.get(name, {"created": {"id": 1}})
            self.reply({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(data)}]}})
    srv = serve(H)
    srv.ran, srv.can_write, srv.url = ran, True, f"http://127.0.0.1:{srv.server_port}/mcp/"
    yield srv
    srv.shutdown()


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))


OWNER = {"user": "o", "operator": True}
VIEWER = {"user": "v", "operator": False}


def test_a_hihi_key_needs_no_address_or_name(hihi_key, state, monkeypatch):
    monkeypatch.setattr(gui, "HIHI_MCP", hihi_key.url)
    places = gui.Places()
    node, _ = places.add("", "", "hll_key")
    assert (node.name, node.url, node.shared) == ("Hi Hi: Shared zine", hihi_key.url, True)
    assert gui.Places().get(node.id).shared                    # still one after a restart
    assert places.add("", "", "hll_key")[0].name == "Hi Hi: Shared zine 2"


def test_an_ordinary_token_still_needs_an_address(state):
    with pytest.raises(gui.Oops):
        gui.Places().add("x", "", "nodetoken")


def test_a_shared_project_opens_with_its_tasks_memory_and_stops(hihi_key, state):
    place, _ = gui.Places().add("", hihi_key.url, "hll_key")
    p = gui.get_project(place, 7, OWNER)
    assert p["name"] == "Shared zine"
    assert [(t["title"], t["due"]) for t in p["tasks"]] == [("fold", "2027-01-02")]
    assert [(m["title"], m["text"]) for m in p["memory"]] == [("paper", "A5")]
    assert p["stops"] == [{"title": "STOP: ask first", "text": "never without a yes"}]
    assert p["notes"] == [{"id": 4, "text": "hello", "author": "io", "date": "2026-12-21"}]
    assert p["can"] == ["create_project_memory", "create_project_note", "create_task"]


def test_what_a_person_writes_goes_to_hihi_in_its_words(hihi_key, state):
    place, _ = gui.Places().add("", hihi_key.url, "hll_key")
    for name, args in (("create_task", {"project_id": 7, "title": "cut", "priority": "medium"}),
                       ("create_project_note", {"project_id": 7, "text": "n"}),
                       ("create_project_memory", {"project_id": 7, "title": "t", "content": "c"})):
        gui.person_call(place, name, args, OWNER, False)
    assert hihi_key.ran[-3:] == [
        ("add_task", {"project_id": 7, "title": "cut", "notes": "", "priority": "normal"}),
        ("add_note", {"project_id": 7, "body": "n"}),
        ("save_memory", {"project_id": 7, "title": "t", "content": "c"})]


def test_a_read_only_sign_in_cannot_write_to_hihi(hihi_key, state):
    place, _ = gui.Places().add("", hihi_key.url, "hll_key")
    before = len(hihi_key.ran)
    out = gui.person_call(place, "create_project_note", {"project_id": 7, "text": "n"}, VIEWER, True)
    assert out["text"].startswith("DENIED") and len(hihi_key.ran) == before


def test_a_read_only_key_offers_nothing_to_write(hihi_key, state):
    hihi_key.can_write = False
    place, _ = gui.Places().add("", hihi_key.url, "hll_key")
    assert gui.get_project(place, 7, OWNER)["can"] == []


# ── Loyd's memory file: Export and Restore (2026-12-30) ──────────────────────

def test_memory_shows_its_version_and_backups_to_an_operator_only(owner, viewer):
    status, b = owner.get("/api/brain")
    assert status == 200 and b["ok"] and b["version"] == b["latest"] and b["counts"]["projects"] == 2
    assert b["backups"] == []
    assert viewer.get("/api/brain")[0] == 403
    assert viewer.post("/api/brain/export")[0] == 403
    assert viewer.post("/api/brain/restore", backup="x")[0] == 403


def test_export_downloads_a_whole_checked_copy(owner, tmp_path):
    import brainfile
    localbrain.create_project("Shed")
    import http.client as hc
    c = hc.HTTPConnection("127.0.0.1", owner.port, timeout=20)
    c.request("POST", "/api/brain/export", "{}", {"X-Hihi": "1", "Cookie": owner.cookie, "Content-Type": "application/json"})
    r = c.getresponse()
    data = r.read()
    assert r.status == 200 and r.getheader("Content-Disposition").startswith('attachment; filename="loyd-memory-')
    got = tmp_path / "got.db"
    got.write_bytes(data)
    found = brainfile.check(str(got))
    assert found["ok"] and found["counts"]["projects"] >= 1, found
    assert [n for n in os.listdir(tmp_path) if n.startswith("loyd-export-")] == []      # temp copy gone


def test_restore_a_backup_from_the_window_and_go_back(owner, tmp_path):
    import brainfile
    db = str(tmp_path / "brain.db")
    owner.get("/api/brain")
    kept = os.path.basename(brainfile.backup(db, "by-hand"))
    localbrain.create_project("Made later")
    status, r = owner.post("/api/brain/restore", backup=kept)
    assert status == 200 and r["backup"].endswith("-before-restore.db")
    assert "Made later" not in json.dumps(localbrain.list_projects())
    assert owner.post("/api/brain/restore", backup=r["backup"])[0] == 200
    assert "Made later" in json.dumps(localbrain.list_projects())
    assert owner.post("/api/brain/restore", backup="../brain.db")[0] == 404
    names = [b["name"] for b in owner.get("/api/brain")[1]["backups"]]
    assert kept in names and r["backup"] in names


def send_file(w, data, **headers):
    import http.client as hc
    c = hc.HTTPConnection("127.0.0.1", w.port, timeout=20)
    c.request("POST", "/api/brain/restore", data, {"X-Hihi": "1", "Cookie": w.cookie,
                                                   "Content-Type": "application/octet-stream", **headers})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def test_restore_from_a_file_sent_from_the_page(owner, tmp_path):
    import brainfile
    other = tmp_path / "friend" / "brain.db"
    other.parent.mkdir()
    brainfile.ensure(str(other))
    import sqlite3
    con = sqlite3.connect(other)
    con.execute("INSERT INTO projects (name, created, updated) VALUES ('From the old laptop', 1, 1)")
    con.commit()
    con.close()
    owner.get("/api/brain")
    status, r = send_file(owner, other.read_bytes())
    assert status == 200 and r["counts"]["projects"] == 1 and r["backup"]
    assert [p["name"] for p in localbrain.list_projects()["projects"]] == ["From the old laptop"]
    assert not [n for n in os.listdir(tmp_path) if n.startswith(".upload-")]


def test_a_bad_or_huge_or_forged_upload_changes_nothing(owner, viewer, server, tmp_path, monkeypatch):
    owner.get("/api/brain")
    db = tmp_path / "brain.db"
    before = db.read_bytes()
    status, r = send_file(owner, b"SQLite format 3\x00" + b"\x00" * 5000)
    assert status == 400 and before == db.read_bytes()
    assert send_file(owner, before, **{"X-Hihi": "0"})[0] == 403             # another site's form
    assert send_file(viewer, before)[0] == 403
    assert send_file(gui_window_without_session(server), before)[0] == 401
    monkeypatch.setenv("LOYD_BRAIN_UPLOAD_MB", "0.001")
    assert send_file(owner, before)[0] == 413
    assert before == db.read_bytes() and not [n for n in os.listdir(tmp_path) if n.startswith(".upload-")]


def gui_window_without_session(server):
    return Window(server.server_port)


def test_hosted_restore_never_takes_more_than_the_copy_may_hold(monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_MAX_MB", "2")
    assert gui.upload_cap() == 2 * 1024 * 1024
    monkeypatch.delenv("LOYD_BRAIN_MAX_MB")
    monkeypatch.delenv("LOYD_BRAIN_UPLOAD_MB", raising=False)
    assert gui.upload_cap() == 512 * 1024 * 1024


def test_the_app_download_skips_the_service_worker():
    with open(os.path.join(gui.STATIC, "sw.js")) as f:
        sw = f.read()
    assert "pathname !== '/'" in sw                                   # a proxied download stalls at 99%
    assert gui.TYPES[".apk"] == "application/vnd.android.package-archive"
