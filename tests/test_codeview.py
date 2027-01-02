"""The window's code view (codeview.py): a folder, a file and what changed, here and on another Loyd."""
import json
import random
import subprocess
from urllib.parse import urlencode

import pytest

import codeview
import tools
from test_gui import Quiet, owner, serve, server, viewer  # noqa: F401


def git(where, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=where, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "shop it's"                          # a space and a quote: paths are never pasted into a command raw
    (r / "css").mkdir(parents=True)
    (r / "css" / "cart.css").write_text("a\nwidth: 640px;\nb\n")
    (r / ".env").write_text("PASSWORD=hunter2\n")
    (r / "pic.bin").write_bytes(b"\0\1\2")
    git(r, "init", "-q", "-b", "main")
    git(r, "add", "-A", "-f")
    git(r, "commit", "-qm", "one")
    (r / "css" / "cart.css").write_text("a\nwidth: 100%;\nb\n")
    (r / ".env").write_text("PASSWORD=hunter3\n")
    (r / "new.txt").write_text("hi\n")
    return r


@pytest.fixture
def far(monkeypatch):
    """Another Loyd that really runs commands, and trims its answers as tools.py does by default."""
    ran = []
    monkeypatch.setattr(tools, "MAX_OUTPUT_CHARS", 2500)
    monkeypatch.setattr(tools, "MAX_OUTPUT_LINES", 50)

    class H(Quiet):
        def do_POST(self):
            m = self.body()
            if m["method"] == "tools/list":
                return self.reply({"result": {"tools": [{"name": "run_shell", "inputSchema": {}}]}})
            cmd = m["params"]["arguments"]["command"]
            ran.append(cmd)
            self.reply({"result": {"content": [{"type": "text", "text": tools.run_shell(cmd)}]}})
    srv = serve(H)
    srv.ran, srv.url = ran, f"http://127.0.0.1:{srv.server_port}/mcp/"
    yield srv
    srv.shutdown()


def look(w, what, on, path):
    return w.get(f"/api/code{what}?" + urlencode(dict(on=on, path=str(path))))


def tie(w, pid, on, path):
    return w.ask("POST", "/api/code/folder", {"place": "local", "id": pid, "on": on, "path": path})


@pytest.fixture(params=["local", "node"])
def on(request, server, far):  # noqa: F811
    if request.param == "local":
        return "local"
    return server.places.add("Far", far.url, "t")[0].id


def test_a_folder_a_file_and_what_changed(owner, repo, on):  # noqa: F811
    status, got = look(owner, "", on, repo)
    assert status == 200, got
    assert got["branch"] == "main" and got["changed"] == 3
    rows = {r["name"]: r for r in got["rows"]}
    assert list(rows)[0] == "css" and rows["css"]["dir"] and rows["css"]["mark"] == "changed"
    assert rows["new.txt"]["mark"] == "new" and rows[".env"]["closed"] and ".git" not in rows
    status, got = look(owner, "/file", on, repo / "css" / "cart.css")
    assert status == 200 and got["text"] == "a\nwidth: 100%;\nb\n"
    assert look(owner, "/file", on, repo / "pic.bin")[1]["text"] is None
    status, got = look(owner, "/changes", on, repo)
    files = {f["name"]: f for f in got["files"]}
    assert "+width: 100%;" in files["css/cart.css"]["text"] and (files["css/cart.css"]["plus"], files["css/cart.css"]["minus"]) == (1, 1)
    assert files[".env"]["text"] is None and got["new"] == ["new.txt"]
    assert "hunter" not in json.dumps(got)


def test_a_long_file_comes_whole_through_a_loyd_who_trims(owner, repo, server, far):  # noqa: F811
    text = "\n".join(str(random.Random(i).random()) for i in range(900)) + "\n"
    (repo / "long.txt").write_text(text)
    nid = server.places.add("Far", far.url, "t")[0].id
    assert look(owner, "/file", nid, repo / "long.txt")[1]["text"] == text
    assert len(far.ran) > 2
    (repo / "long.txt").write_bytes(random.Random(1).randbytes(150_000).replace(b"\0", b"1"))
    status, got = look(owner, "/file", nid, repo / "long.txt")
    assert status == 400 and "too big" in got["error"]


def test_keys_stay_closed_also_through_a_link(owner, repo, on):  # noqa: F811
    (repo / "notes.txt").symlink_to(repo / ".env")
    for name in (".env", "notes.txt"):
        status, got = look(owner, "/file", on, repo / name)
        assert status == 400 and "Kept closed" in got["error"] and "hunter" not in json.dumps(got)
    for p in ("/a/.env.local", "/a/prod.env", "/a/x.pem", "/root/.ssh/config", "/a/id_ed25519", "/a/secrets.yml"):
        assert codeview.closed(p), p
    for p in ("/a/.env.example", "/a/environment.py", "/a/keys.py", "/a/secretguard.py"):
        assert not codeview.closed(p), p


def test_bad_paths_and_plain_folders_are_said_plainly(owner, tmp_path, on):  # noqa: F811
    plain = tmp_path / "plain"
    plain.mkdir()
    assert look(owner, "", on, plain)[1]["root"] == ""
    assert "git repository" in look(owner, "/changes", on, plain)[1]["error"]
    assert "no such folder" in look(owner, "", on, tmp_path / "nope")[1]["error"]
    assert "gone" in look(owner, "/file", on, tmp_path / "nope")[1]["error"]
    for bad in ("etc", "/a\nb", "$(id)"):
        assert "full path" in look(owner, "", on, bad)[1]["error"]


def test_only_an_operator_and_only_machines(viewer, owner, repo, monkeypatch):  # noqa: F811
    for what in ("", "/file", "/changes"):
        assert look(viewer, what, "local", repo)[0] == 403
    assert viewer.get("/api/code/folder?place=local&id=1")[0] == 403
    assert tie(viewer, 1, "local", str(repo))[0] == 403
    monkeypatch.setattr("gui.Local.names", lambda self: {"list_projects"})
    assert "isn't a machine" in look(owner, "", "local", repo)[1]["error"]


def test_a_project_points_at_a_folder_on_a_machine(owner, repo, server, far):  # noqa: F811
    nid = server.places.add("Far", far.url, "t")[0].id
    at = "/api/code/folder?place=local&id=4"
    assert owner.get(at)[1] == {"folder": None}
    assert tie(owner, 4, nid, str(repo / "nope"))[0] == 400
    assert tie(owner, 4, nid, str(repo))[1]["folder"]["path"] == str(repo)
    assert owner.get(at)[1]["folder"]["on"] == nid
    server.places.remove(nid)
    assert owner.get(at)[1] == {"folder": None, "gone": "Far"}


def test_looking_changes_nothing_and_runs_nothing_of_the_repos(owner, repo, tmp_path):  # noqa: F811
    ran = tmp_path / "ran"
    git(repo, "config", "core.fsmonitor", f"touch '{ran}'; false")
    git(repo, "config", "diff.external", f"touch '{ran}'; false")
    ran.unlink(missing_ok=True)
    before = (repo / ".git" / "index").stat().st_mtime_ns
    for what in ("", "/changes"):
        assert look(owner, what, "local", repo)[0] == 200
    assert not ran.exists() and (repo / ".git" / "index").stat().st_mtime_ns == before
