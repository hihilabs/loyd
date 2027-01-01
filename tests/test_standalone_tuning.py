"""Standalone tuning (Binsky-Box self-test, 2026-12-26): 16K context, no tools that can only
fail, and the NVIDIA card through CDI when Docker offers it."""
import json
import os
import subprocess
import sys

import gpuload
import kits
import loyd_core
import profiles

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STACK = os.path.join(ROOT, "deploy", "standalone")


def programs(folder, names):
    folder.mkdir()
    for p in names:
        (folder / p).write_text("#!/bin/sh\n")
        (folder / p).chmod(0o755)
    return folder


def menu(tmp_path, installed, **env):
    """Loyd's tool menu in a fresh process whose PATH holds only `installed`."""
    code = ("import profiles; profiles.apply(); import tools, json; "
            "print(json.dumps([[s['function']['name'] for s in tools.TOOL_SCHEMAS],"
            " tools.execute_tool('ops_containers', {}) if not tools._REMOTE else '']))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True,
                         env={"PATH": str(programs(tmp_path / "bin", installed)), "HOME": str(tmp_path),
                              "LOYD_PROFILE": "standalone", "LOYD_BRAIN_DB": str(tmp_path / "b.db"), **env})
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_tools_without_their_program_stay_off_the_menu(tmp_path):
    names, ran = menu(tmp_path, ["df", "free", "uptime", "nvidia-smi"])
    assert {"ops_disk_usage", "ops_memory", "ops_gpu_status", "netdiag_port", "list_projects"} <= set(names)
    assert not {"ops_containers", "restart_container", "netdiag_ping", "netdiag_dns_lookup", "tmux_read"} & set(names)
    assert "docker isn't installed" in ran


def test_a_remote_box_keeps_the_whole_menu(tmp_path):
    names, _ = menu(tmp_path, [], LOYD_REMOTE="root@127.0.0.1")
    assert {"ops_containers", "netdiag_ping", "restart_container"} <= set(names)


def test_shipped_kit_commands_say_what_they_need():
    for k in ("ops", "netdiag"):
        for c in kits.load_kit(os.path.join(ROOT, "kits", f"{k}.json"))["commands"]:
            assert c.get("needs") or c["run"].startswith("python3"), c["name"]


def test_context_window_setting(monkeypatch):
    monkeypatch.delenv("LOYD_NUM_CTX", raising=False)
    assert loyd_core.LoydAgent().num_ctx == 8192
    monkeypatch.setenv("LOYD_NUM_CTX", profiles.load("standalone", os.path.join(ROOT, "profiles"))["LOYD_NUM_CTX"])
    assert loyd_core.LoydAgent().num_ctx == 16384
    assert loyd_core.LoydAgent(num_ctx=4096).num_ctx == 4096


def test_nvidia_goes_through_cdi_only_when_docker_lists_it(tmp_path):
    bin_ = programs(tmp_path / "bin", [])
    for listed, want in (('[{"Source":"cdi","ID":"nvidia.com/gpu=all"}]', "compose.cdi.yml"), ("null", "compose.gpu.yml")):
        (bin_ / "docker").write_text(f"#!/bin/sh\necho '{listed}'\n")
        (bin_ / "docker").chmod(0o755)
        out = subprocess.run(["bash", os.path.join(STACK, "gpu.sh"), "files", "nvidia"], capture_output=True, text=True,
                             check=True, env={"PATH": f"{bin_}:/usr/bin:/bin"}).stdout.strip()
        assert out == f"docker-compose.yml:{want}"
        assert os.path.exists(os.path.join(STACK, want))


def test_container_only_views_are_marked():
    cmds = {c["name"]: c for c in kits.load_kit(os.path.join(ROOT, "kits", "netdiag.json"))["commands"]}
    assert [n for n, c in cmds.items() if c.get("host")] == ["interfaces", "neighbors", "listening"]


SMI = ("index, name, memory.used [MiB], memory.total [MiB], utilization.gpu [%], temperature.gpu, power.draw [W]\n"
       "0, NVIDIA GeForce RTX 4060 Ti, {used} MiB, 16380 MiB, {util} %, 45, 30.00 W\n")
MINE = [("qwen3.5:4b", 4_600_000_000)]


def test_gpu_answer_leaves_loyds_own_model_out():
    idle = gpuload.summary(SMI.format(used=5700, util=3), MINE)
    assert "NOT busy" in idle and "holds 4.3 GB and everything else 1.3 GB" in idle
    assert "BUSY with other programs" in gpuload.summary(SMI.format(used=9000, util=80), MINE)


def test_gpu_answer_stays_quiet_when_it_cannot_tell():
    one = SMI.format(used=5700, util=3)
    assert gpuload.summary(one, []) == ""                                   # no local model on the card
    assert gpuload.summary(one + one.splitlines()[1] + "\n", MINE) == ""    # two cards: which is his?
    assert gpuload.summary(SMI.format(used=900, util=3), MINE) == ""        # his model isn't on this card
    assert gpuload.summary("nvidia-smi: not found", MINE) == ""


def test_eval_scores_the_menu_this_box_shows(monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import eval_tools as ev
    import tools
    seen = []
    monkeypatch.setattr(ev, "chat", lambda url, model, messages, schemas, *a, **k: seen.append(schemas) or {"content": "x"})
    full = ev.run("m", "http://x", ["ops"])
    monkeypatch.setattr(tools, "MISSING_TOOLS", {"ops_containers": "docker isn't installed"})
    cut = ev.run("m", "http://x", ["ops"])
    assert full["skipped"] == 0 and cut["skipped"] > 0
    assert cut["total"]["n"] == full["total"]["n"] - cut["skipped"]
    assert "ops_containers" not in {s["function"]["name"] for s in seen[-1]}


def app(tmp_path, body, **env):
    """Run one snippet with Hi Hi's functions loaded, but not its main."""
    src = open(os.path.join(ROOT, "deploy", "desktop", "hihi")).read().replace('\nmain "$@"', "")
    (tmp_path / "app.sh").write_text(src + "\n" + body)
    return subprocess.run(["bash", str(tmp_path / "app.sh")], capture_output=True, text=True, timeout=20,
                          env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TERM": "dumb", **env}).stdout


def test_app_notices_a_lost_card(tmp_path):
    for said, want in (("Failed to initialize NVML: Unknown Error", "lost"), ("GPU 0: RTX 4060 Ti", "fine"), ("", "fine")):
        assert app(tmp_path, f'dq() {{ echo "{said}"; }}; card_lost && echo lost || echo fine').strip() == want


def test_update_refreshes_the_app_itself_once(tmp_path):
    """An old launcher is replaced by the checkout's; an up-to-date one is left alone."""
    home, desk = tmp_path / "h", tmp_path / "h" / ".local/share/hihi/loyd/deploy/desktop"
    desk.mkdir(parents=True)
    bin_ = home / ".local/bin"
    bin_.mkdir(parents=True)
    real = os.path.join(ROOT, "deploy", "desktop")
    for f in os.listdir(real):
        if not os.path.isfile(os.path.join(real, f)):  # e.g. __pycache__ left by an earlier test
            continue
        (desk / f).write_bytes(open(os.path.join(real, f), "rb").read())
    src = (desk / "hihi").read_text().replace('\nmain "$@"', '\npause() { :; }; [ -n "${ONCE:-}" ] && { echo restarted; exit; }\n'
                                              'export ONCE=1; refresh_app; echo same')
    (desk / "hihi").write_text(src)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "TERM": "dumb"}
    (bin_ / "hihi").write_text(src + "\n# old copy\n")
    old = subprocess.run(["bash", str(bin_ / "hihi")], capture_output=True, text=True, timeout=20,
                         env={**env, "HIHI_BRANCH": "dev"})
    assert "restarted" in old.stdout, old.stderr
    assert '${HIHI_BRANCH:-dev}' in (bin_ / "hihi").read_text()
    again = subprocess.run(["bash", str(bin_ / "hihi")], capture_output=True, text=True, timeout=20, env=env)
    assert again.stdout.strip() == "same"


# ── releases: Update follows the newest release tag (2026-12-30) ─────────────

def _git(*a, cwd=None):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main", *a],
                   cwd=cwd, check=True, capture_output=True, text=True)


def _repo(tmp_path, tags):
    """A repo with one commit per tag, tagged in order, so each tag is a newer commit."""
    src = tmp_path / "src"
    src.mkdir()
    _git("init", "-q", cwd=src)
    for t in tags:
        (src / "v.txt").write_text(t)
        _git("add", "v.txt", cwd=src)
        _git("commit", "-qm", t, cwd=src)
        _git("tag", "-a", t, "-m", t, cwd=src)
    return src


def test_newest_release_is_the_highest_plain_version(tmp_path):
    src = _repo(tmp_path, ["v0.9.0", "v0.10.0", "v1.0.0-rc1", "nightly", "v0.2"])
    got = app(tmp_path, f'newest_release "{src}"').strip()
    assert got == "v0.10.0"                                   # not v0.9.0 (text order), not the rc
    assert app(tmp_path, f'HIHI_REPO="{src}"; loyd_ref', HIHI_BRANCH="main").strip() == "main"
    assert app(tmp_path, f'HIHI_REPO="{src}"; loyd_ref').strip() == "v0.10.0"   # release is the default
    assert app(tmp_path, f'HIHI_REPO="{tmp_path}/none"; loyd_ref').strip() == "main"


def test_update_moves_a_release_install_to_the_newest_tag(tmp_path):
    src = _repo(tmp_path, ["v0.1.0"])
    loyd = tmp_path / ".local/share/hihi/loyd"
    _git("clone", "-q", "--depth", "1", "--branch", "v0.1.0", f"file://{src}", str(loyd))
    out = app(tmp_path, 'get_update && echo ok')
    assert "newest release (v0.1.0)" in out and "ok" in out
    (src / "v.txt").write_text("v0.2.0")
    _git("commit", "-qam", "two", cwd=src)
    _git("tag", "-a", "v0.2.0", "-m", "v0.2.0", cwd=src)
    out = app(tmp_path, 'get_update && echo ok')
    assert "Moving Loyd to v0.2.0 (from v0.1.0)" in out and "ok" in out
    assert (loyd / "v.txt").read_text() == "v0.2.0"
    assert "newest release (v0.2.0)" in app(tmp_path, 'get_update')


def test_update_on_a_branch_still_pulls(tmp_path):
    src = _repo(tmp_path, ["v0.1.0"])
    loyd = tmp_path / ".local/share/hihi/loyd"
    _git("clone", "-q", "--branch", "main", f"file://{src}", str(loyd))
    (src / "v.txt").write_text("later")
    _git("commit", "-qam", "later", cwd=src)
    assert "ok" in app(tmp_path, 'get_update && echo ok', HIHI_BRANCH="main")
    assert (loyd / "v.txt").read_text() == "later"


def test_a_window_left_open_across_an_app_update_notices(tmp_path):
    """bash keeps running the Hi Hi it loaded; Update restarts into the new one first."""
    assert app(tmp_path, 'stale_self && echo stale || echo same').strip() == "same"
    assert app(tmp_path, 'echo "# newer" >> "$HIHI_SELF"; stale_self && echo stale || echo same').strip() == "stale"


def _diverged(tmp_path):
    """A branch install with one commit made here while the download moved on without it."""
    src = _repo(tmp_path, ["v0.1.0"])
    loyd = tmp_path / ".local/share/hihi/loyd"
    _git("clone", "-q", "--branch", "main", f"file://{src}", str(loyd))
    (loyd / "mine.txt").write_text("made on this box")
    _git("add", "mine.txt", cwd=loyd)
    _git("commit", "-qm", "box-only fix", cwd=loyd)
    (src / "v.txt").write_text("later")
    _git("commit", "-qam", "later", cwd=src)
    return src, loyd


def _head(loyd, ref="HEAD"):
    return subprocess.run(["git", "-C", str(loyd), "rev-parse", ref], capture_output=True, text=True).stdout.strip()


def test_a_diverged_branch_is_explained_and_left_alone_without_a_yes(tmp_path):
    src, loyd = _diverged(tmp_path)
    before = _head(loyd)
    out = app(tmp_path, 'get_update && echo ok || echo stopped', HIHI_BRANCH="main")
    assert "1 change(s) of its own" in out and "box-only fix" in out
    assert "Nothing was changed" in out and "stopped" in out
    assert _head(loyd) == before and (loyd / "v.txt").read_text() == "v0.1.0"


def test_a_diverged_branch_moves_on_a_yes_and_keeps_its_commits(tmp_path):
    src, loyd = _diverged(tmp_path)
    mine = _head(loyd)
    out = app(tmp_path, 'ask() { return 0; }; get_update && echo ok', HIHI_BRANCH="main")
    assert "Kept on branch hihi-kept-" in out and "ok" in out
    assert (loyd / "v.txt").read_text() == "later" and not (loyd / "mine.txt").exists()
    kept = subprocess.run(["git", "-C", str(loyd), "branch", "--list", "hihi-kept-*", "--format=%(objectname)"],
                          capture_output=True, text=True).stdout.split()
    assert kept == [mine]


def test_a_pinned_copy_is_not_pulled_onto_some_branch(tmp_path):
    """The old Update ran `git pull` on a tag checkout, which grabbed the first fetched branch."""
    src = _repo(tmp_path, ["v0.1.0"])
    loyd = tmp_path / ".local/share/hihi/loyd"
    _git("clone", "-q", "--depth", "1", "--branch", "v0.1.0", f"file://{src}", str(loyd))
    before = _head(loyd)
    out = app(tmp_path, 'get_update && echo ok || echo stopped', HIHI_BRANCH="main")
    assert "pinned to one version" in out and "stopped" in out and _head(loyd) == before


def test_hand_edits_stop_an_update_before_anything_moves(tmp_path):
    src = _repo(tmp_path, ["v0.1.0"])
    loyd = tmp_path / ".local/share/hihi/loyd"
    _git("clone", "-q", "--branch", "main", f"file://{src}", str(loyd))
    (loyd / "v.txt").write_text("edited here")
    (src / "v.txt").write_text("later")
    _git("commit", "-qam", "later", cwd=src)
    out = app(tmp_path, 'ask() { return 0; }; get_update && echo ok || echo stopped', HIHI_BRANCH="main")
    assert "changed on this computer" in out and "v.txt" in out and "stopped" in out
    assert (loyd / "v.txt").read_text() == "edited here"


def test_a_release_move_keeps_commits_made_on_the_pinned_version(tmp_path):
    src = _repo(tmp_path, ["v0.1.0"])
    loyd = tmp_path / ".local/share/hihi/loyd"
    _git("clone", "-q", "--depth", "1", "--branch", "v0.1.0", f"file://{src}", str(loyd))
    (loyd / "mine.txt").write_text("x")
    _git("add", "mine.txt", cwd=loyd)
    _git("commit", "-qm", "made on the tag", cwd=loyd)
    mine = _head(loyd)
    (src / "v.txt").write_text("v0.2.0")
    _git("commit", "-qam", "two", cwd=src)
    _git("tag", "-a", "v0.2.0", "-m", "v0.2.0", cwd=src)
    out = app(tmp_path, 'get_update && echo ok || echo stopped')
    assert "made on the tag" in out and "stopped" in out and _head(loyd) == mine
    out = app(tmp_path, 'ask() { return 0; }; get_update && echo ok')
    assert "Moving Loyd to v0.2.0" in out and "ok" in out and (loyd / "v.txt").read_text() == "v0.2.0"
    assert mine in subprocess.run(["git", "-C", str(loyd), "branch", "--list", "hihi-kept-*", "--format=%(objectname)"],
                                  capture_output=True, text=True).stdout
