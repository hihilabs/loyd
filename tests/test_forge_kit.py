"""The forge kit's real command lines (curl + python3 through bash) against a stand-in Forgejo:
what Loyd reads back, that the token never rides on a command line, and that merge and tag
refuse when they should."""
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import kits

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "stand-in-token-0123456789"
SHA = "a" * 40
pytestmark = pytest.mark.skipif(not (shutil.which("curl") and shutil.which("bash")), reason="needs curl and bash")


def _pr(n, **over):
    pr = {"id": n, "number": n, "title": f"Pull {n}", "state": "open", "merged": False, "mergeable": True,
          "body": "What it does.\nSecond line.", "additions": 12, "deletions": 3, "changed_files": 2,
          "updated_at": "2027-01-02T10:00:00Z", "user": {"login": "sam"}, "merge_commit_sha": None,
          "url": f"http://stand-in/pulls/{n}", "head": {"ref": f"feature-{n}", "sha": SHA}, "base": {"ref": "main"}}
    pr.update(over)
    return pr


class Forge:
    """What the stand-in holds; tests change it to set up a case."""

    def __init__(self):
        self.pulls = {7: _pr(7), 8: _pr(8, mergeable=False, head={"ref": "feature-8", "sha": "b" * 40})}
        self.state = {SHA: "success", "b" * 40: "failure"}
        self.tags = [{"name": "v0.1.0", "message": "first\nmore", "commit": {"sha": "c" * 40}}]
        self.seen = []                                   # (method, path, body)
        self.command_lines = []

    def status(self, sha):
        s = self.state.get(sha, "")
        rows = [] if not s else [{"context": "tests / pytest (3.12)", "status": s, "description": "ran"}]
        return {"state": s, "statuses": rows}


@pytest.fixture()
def forge(tmp_path):
    box = Forge()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            raw = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _route(self, method):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            path, _, query = self.path.partition("?")
            box.seen.append((method, self.path, body))
            if self.headers.get("Authorization") != f"token {TOKEN}":
                return self._send(401, {"message": "token is required", "url": "http://stand-in/api/swagger"})
            repo = "/api/v1/repos/acme/app"
            if path == "/api/v1/repos/search":
                return self._send(200, {"ok": True, "data": [
                    {"full_name": "acme/app", "default_branch": "main", "open_pr_counter": 2, "updated_at": "2027-01-02T09:00:00Z"},
                    {"full_name": "acme/site", "default_branch": "trunk", "open_pr_counter": 0, "updated_at": "2026-12-30T09:00:00Z", "mirror": True}]})
            if not path.startswith(repo):
                return self._send(404, {"message": "The target couldn't be found.", "url": "http://stand-in/api/swagger"})
            rest = path[len(repo):]
            if rest == "":
                return self._send(200, {"id": 1, "full_name": "acme/app", "default_branch": "main"})
            if rest == "/pulls":
                want = dict(p.split("=") for p in query.split("&")).get("state", "open")
                return self._send(200, [p for p in box.pulls.values() if want == "all" or p["state"] == want])
            if rest.startswith("/pulls/"):
                bits = rest.split("/")
                pr = box.pulls.get(int(bits[2]))
                if pr is None:
                    return self._send(404, {"message": "The target couldn't be found.", "url": "http://stand-in/api/swagger"})
                if len(bits) == 3:
                    return self._send(200, pr)
                if bits[3] == "files":
                    return self._send(200, [{"filename": "app/views.py", "additions": 10, "deletions": 3, "status": "changed"},
                                            {"filename": "app/new.py", "additions": 2, "deletions": 0, "status": "added"}])
                if bits[3] == "merge" and method == "POST":
                    if body.get("head_commit_id") != pr["head"]["sha"]:
                        return self._send(409, {"message": "head out of date", "url": "http://stand-in/api/swagger"})
                    pr.update(merged=True, state="closed", merge_commit_sha="d" * 40)
                    return self._send(200, {})
            if rest.startswith("/commits/") and rest.endswith("/status"):
                ref = rest[len("/commits/"):-len("/status")]
                return self._send(200, box.status(SHA if ref in ("main", "v0.1.0") else ref))
            if rest == "/commits":
                at = dict(p.split("=") for p in query.split("&")).get("sha", "main")
                if len(at) == 40:                            # a commit id is its own newest commit
                    return self._send(200, [{"sha": at, "commit": {"message": "x", "author": {"name": "Sam", "date": "2027-01-02T08:00:00Z"}}}])
                return self._send(200, [{"sha": SHA, "commit": {"message": "Fix the thing\n\nbody", "author": {"name": "Sam", "date": "2027-01-02T08:00:00Z"}}}])
            if rest == "/tags" and method == "GET":
                return self._send(200, box.tags)
            if rest == "/tags" and method == "POST":
                if any(t["name"] == body["tag_name"] for t in box.tags):
                    return self._send(409, {"message": "tag already exists", "url": "http://stand-in/api/swagger"})
                box.tags.insert(0, {"name": body["tag_name"], "message": body["message"], "commit": {"sha": body["target"]}})
                return self._send(201, box.tags[0])
            if rest == "/actions/tasks":
                return self._send(200, {"total_count": 1, "workflow_runs": [
                    {"status": "running", "head_branch": "feature-7", "name": "pytest (3.12)", "head_sha": SHA, "run_started_at": "2027-01-02T10:01:00Z"}]})
            return self._send(404, {"message": "The target couldn't be found.", "url": "http://stand-in/api/swagger"})

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    token_file = tmp_path / "forge.token"
    token_file.write_text(TOKEN + "\n")
    conf = tmp_path / "forge.conf"
    conf.write_text(f"# stand-in\nurl=http://127.0.0.1:{srv.server_port}/\ntoken_file={token_file}\nrepo=acme/app\n")
    kit = kits.load_kit(os.path.join(ROOT, "kits", "forge.json"))

    def run(name, **args):
        cmd = next(c for c in kit["commands"] if c["name"] == name)
        line = kits.render("forge", cmd, args)
        box.command_lines.append(line)
        p = subprocess.run(["bash", "-c", line], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "LOYD_FORGE_CONF": str(conf), "HOME": str(tmp_path)})
        return p.returncode, p.stdout + p.stderr

    box.run, box.conf = run, conf
    yield box
    srv.shutdown()


def test_reading_pull_requests_tests_commits_and_tags(forge):
    code, out = forge.run("repos")
    assert code == 0 and "acme/app  branch main  open pull requests 2" in out and "acme/site" in out and "(mirror)" in out
    code, out = forge.run("pulls")
    assert code == 0, out
    seven, eight = [l for l in out.splitlines() if l.startswith("#7")][0], [l for l in out.splitlines() if l.startswith("#8")][0]
    assert "[feature-7 -> main]  can merge  by sam" in seven and seven.endswith("tests: passed")
    assert "CONFLICTS" in eight and eight.endswith("tests: FAILED")
    code, out = forge.run("pull", number=7)
    assert code == 0 and "#7 Pull 7" in out and "+12 -3 in 2 files" in out and "What it does." in out
    assert "Tests: passed" in out and "passed  tests / pytest (3.12)" in out
    assert "+10 -3  app/views.py" in out and "+2 -0  app/new.py  (added)" in out
    code, out = forge.run("checks")
    assert code == 0 and "acme/app at main (aaaaaaaa)" in out and "Tests: passed" in out
    assert "at v0.1.0 (aaaaaaaa)" in forge.run("checks", ref="v0.1.0")[1]      # a tag is looked up to its commit
    assert "Tests: FAILED" in forge.run("checks", ref="b" * 40)[1]
    assert "Tests: none have run" in forge.run("checks", ref="e" * 40)[1]
    assert "aaaaaaaa  2027-01-02T08:00  Sam  Fix the thing" in forge.run("commits", count=1)[1]
    assert forge.run("commits", branch="release-1")[0] == 0
    assert "sha=release-1" in [p for m, p, b in forge.seen if "/commits?" in p][-1]
    assert "v0.1.0  cccccccc  first" in forge.run("tags")[1]
    out = forge.run("runs")[1]
    assert "1 of the newest 1 runs are running or waiting." in out and "running  feature-7  pytest (3.12)  aaaaaaaa" in out


def test_a_named_repository_wins_over_the_default_and_a_missing_one_says_so(forge):
    code, out = forge.run("pulls", repo="acme/nothere")
    assert "Forge said: The target" in out
    forge.conf.write_text("\n".join(l for l in forge.conf.read_text().splitlines() if not l.startswith("repo=")) + "\n")
    code, out = forge.run("tags")
    assert code == 2 and "Say which repository" in out


def test_the_token_is_never_on_a_command_line_or_in_what_comes_back(forge):
    for name, args in (("repos", {}), ("pulls", {}), ("pull", {"number": 7}), ("checks", {}), ("tags", {})):
        code, out = forge.run(name, **args)
        assert TOKEN not in out
    assert all(TOKEN not in line for line in forge.command_lines)
    assert "curl -sS -m 20 -K -" in forge.command_lines[0]            # the header goes to curl on stdin


def test_no_conf_or_a_wrong_token_is_said_plainly(forge, tmp_path):
    (tmp_path / "forge.token").write_text("wrong\n")
    assert "Forge said: token is required" in forge.run("repos")[1]
    forge.conf.unlink()
    code, out = forge.run("pulls")
    assert code == 2 and "Forge is not set up where Loyd acts" in out


def test_merge_goes_through_only_when_it_is_clean_and_tested(forge):
    code, out = forge.run("merge", number=8)
    assert code == 1 and "has conflicts" in out
    forge.state[SHA] = "pending"
    code, out = forge.run("merge", number=7)
    assert code == 1 and "tests on pull request 7 are running" in out
    forge.state[SHA] = "failure"
    assert "are FAILED" in forge.run("merge", number=7)[1]
    del forge.state[SHA]
    code, out = forge.run("merge", number=7)
    assert code == 1 and "no tests have run" in out
    assert not any(m == "POST" for m, p, b in forge.seen)             # nothing was sent so far
    forge.state[SHA] = "success"
    code, out = forge.run("merge", number=7, style="squash")
    assert code == 0 and "Merged pull request #7 into main as dddddddd." in out
    assert [b for m, p, b in forge.seen if m == "POST"] == [{"Do": "squash", "head_commit_id": SHA}]
    code, out = forge.run("merge", number=7)
    assert code == 1 and "already merged" in out
    assert "Forge said: The target" in forge.run("merge", number=99)[1]


def test_merge_of_an_untested_pull_request_needs_saying_so(forge):
    del forge.state[SHA]
    code, out = forge.run("merge", number=7, untested="yes")
    assert code == 0 and "Merged pull request #7" in out


def test_tag_lands_on_the_main_branch_head_and_never_twice(forge):
    code, out = forge.run("tag", tag="v0.2.0", message="Rooms, notes (and more)")
    assert code == 0 and "Tagged acme/app v0.2.0 at aaaaaaaa." in out
    assert [b for m, p, b in forge.seen if m == "POST"] == [{"tag_name": "v0.2.0", "target": SHA, "message": "Rooms, notes (and more)"}]
    code, out = forge.run("tag", tag="v0.2.0")
    assert code == 1 and "already exists" in out
    for bad in ("latest", "v1", "v0.2.0; rm -rf /", "v0.2.0 x"):
        with pytest.raises(kits.KitError):
            kits.render("forge", next(c for c in kits.load_kit(os.path.join(ROOT, "kits", "forge.json"))["commands"]
                                      if c["name"] == "tag"), {"tag": bad})


def test_sync_runs_the_conf_line_or_says_there_is_none(forge, tmp_path):
    code, out = forge.run("sync")
    assert code == 2 and "no sync= line" in out
    forge.conf.write_text(forge.conf.read_text() + f"sync=echo copied > {tmp_path}/ran; echo two branches forward\n")
    code, out = forge.run("sync")
    assert code == 0 and "two branches forward" in out and (tmp_path / "ran").read_text() == "copied\n"


def test_writes_wait_for_a_supervised_run_and_reads_are_on():
    kit = kits.load_kit(os.path.join(ROOT, "kits", "forge.json"))
    assert {c["name"] for c in kit["commands"] if c["mode"] == "write"} == {"merge", "tag", "sync"}
    assert not any(c.get("verified") for c in kit["commands"] if c["mode"] == "write")
    assert all(c.get("verified") for c in kit["commands"] if c["mode"] == "read")
