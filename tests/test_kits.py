"""Kit framework: load-time validation, param checks + quoting, verified gating,
write tools gated like core writes, shipped kits valid."""
import json
import os
import re
import subprocess

import pytest

import kits
import tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _kit(tmp_path, cmds, name="demo"):
    (tmp_path / f"{name}.json").write_text(json.dumps({"name": name, "description": "d", "commands": cmds}))
    return tmp_path


def _install(tmp_path, cmds, runner=None, name="demo"):
    schemas, impl, writes = [{"function": {"name": "run_shell"}}], {}, set()
    seen = []
    runner = runner or (lambda line, t: seen.append((line, t)) or "ran")
    kits.install(schemas, impl, writes, runner, names=[name], directory=_kit(tmp_path, cmds, name))
    return schemas, impl, writes, seen


GOOD = {"name": "logs", "mode": "read", "verified": True, "description": "tail logs",
        "params": {"name": {"type": "string", "pattern": "^[a-z0-9-]+$"},
                   "lines": {"type": "integer", "min": 1, "max": 500, "default": 50}},
        "run": "docker logs --tail {lines} {name} --format '{{.Names}}'"}


def test_render_validates_and_quotes(tmp_path):
    schemas, impl, writes, seen = _install(tmp_path, [GOOD])
    assert impl["demo_logs"]({"name": "web-1"}, False) == "ran"
    assert seen[-1] == ("docker logs --tail 50 web-1 --format '{{.Names}}'", 30)
    assert impl["demo_logs"]({"name": "web; rm -rf /"}, False).startswith("ERROR")
    assert impl["demo_logs"]({"name": "web", "lines": 9999}, False).startswith("ERROR")
    assert impl["demo_logs"]({"name": "web", "evil": "x"}, False).startswith("ERROR")
    assert impl["demo_logs"]({}, False).startswith("ERROR")          # required param
    assert len(seen) == 1                                            # nothing bad ran
    s = next(x for x in schemas if x["function"]["name"] == "demo_logs")["function"]
    assert s["parameters"]["required"] == ["name"]
    assert s["parameters"]["properties"]["lines"]["maximum"] == 500


def test_values_are_shell_quoted(tmp_path):
    cmd = dict(GOOD, params={"q": {"type": "string", "pattern": "^[a-z ]+$"}}, run="grep {q} f")
    _, impl, _, seen = _install(tmp_path, [cmd])
    impl["demo_logs"]({"q": "two words"}, False)
    assert seen[-1][0] == "grep 'two words' f"


@pytest.mark.parametrize("bad, msg", [
    (dict(GOOD, params={"x": {"type": "string"}}, run="echo {x}"), "pattern"),
    (dict(GOOD, params={"x": {"type": "string", "pattern": "[a-z]+"}}, run="echo {x}"), "anchored"),
    (dict(GOOD, params={}, run="echo {x}"), "not a declared param"),
    (dict(GOOD, mode="maybe"), "mode"),
    (dict(GOOD, timeout=5000), "timeout"),
    (dict(GOOD, name="Bad Name"), "command name"),
    (dict(GOOD, params={"n": {"type": "integer", "min": 1}}), "min"),
])
def test_bad_kits_fail_loudly(tmp_path, bad, msg):
    with pytest.raises(kits.KitError, match=msg):
        _install(tmp_path, [bad])


def test_core_tool_collision_rejected(tmp_path):
    with pytest.raises(kits.KitError, match="collides"):
        _install(tmp_path, [dict(GOOD, name="shell")], name="run")


def test_unverified_hidden_and_refused(tmp_path):
    schemas, impl, writes, seen = _install(tmp_path, [dict(GOOD, verified=False)])
    assert "demo_logs" not in [s["function"]["name"] for s in schemas]
    assert impl["demo_logs"]({"name": "web"}, False).startswith("REFUSED")
    assert not seen


def test_write_commands_are_write_tools(tmp_path):
    _, _, writes, _ = _install(tmp_path, [dict(GOOD, mode="write")])
    assert "demo_logs" in writes


def test_readonly_caller_denied_kit_write(monkeypatch, tmp_path):
    schemas, impl, writes = list(tools.TOOL_SCHEMAS), dict(tools._IMPL), set(tools.WRITE_TOOLS)
    kits.install(schemas, impl, writes, lambda l, t: "ran", names=["demo"],
                 directory=_kit(tmp_path, [dict(GOOD, mode="write", run="docker restart {name}")]))
    monkeypatch.setattr(tools, "_IMPL", impl)
    monkeypatch.setattr(tools, "WRITE_TOOLS", writes)
    assert tools.execute_tool("demo_logs", {"name": "web"}, readonly=True).startswith("DENIED")
    assert tools.execute_tool("demo_logs", {"name": "web"}) == "ran"


@pytest.mark.parametrize("name", ["ops", "hihilabs", "netdiag", "forge", "server", "resources"])
def test_shipped_kits_load(name):
    kit = kits.load_kit(os.path.join(ROOT, "kits", f"{name}.json"),
                        reserved={s["function"]["name"] for s in tools.TOOL_SCHEMAS})
    assert kit["commands"]


def test_hihilabs_write_commands_stay_unverified_until_a_supervised_run():
    kit = kits.load_kit(os.path.join(ROOT, "kits", "hihilabs.json"))
    assert not any(c.get("verified") for c in kit["commands"] if c["mode"] == "write")
    assert {c["name"] for c in kit["commands"] if c.get("verified")} >= {"check", "pending_migrations", "logs"}


def test_ops_kit_renders_through_real_runner(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "_exec", lambda line, **kw: calls.append((line, kw)) or
                        type("P", (), {"stdout": "ok", "stderr": "", "returncode": 0})())
    schemas, impl, writes = [], {}, set()
    kits.install(schemas, impl, writes, tools._run_kit_command, names=["ops"])
    assert impl["ops_container_logs"]({"name": "camagent-worker-gpu1", "lines": 20}, False) == "ok"
    assert calls[-1] == ("docker logs --tail 20 camagent-worker-gpu1 2>&1", {"timeout": 60})
    impl["ops_containers"]({}, False)
    assert "{{.Names}}" in calls[-1][0]


def _netdiag():
    return kits.load_kit(os.path.join(ROOT, "kits", "netdiag.json"))


def _cmd(kit, name):
    return next(c for c in kit["commands"] if c["name"] == name)


def test_netdiag_all_read_only_and_verified():
    k = _netdiag()
    assert all(c["mode"] == "read" and c["verified"] for c in k["commands"])


@pytest.mark.parametrize("bad", ["-oProxyCommand=x", "a;b", "a b", "$(id)", "`id`", ""])
def test_netdiag_host_rejects_option_and_shell_injection(bad):
    with pytest.raises(kits.KitError):
        kits.render("netdiag", _cmd(_netdiag(), "ping"), {"host": bad})


def test_netdiag_url_rejects_query_and_odd_schemes():
    c = _cmd(_netdiag(), "http")
    for bad in ["https://x.com/?a=1", "file:///etc/passwd", "https://x.com/$(id)", "gopher://x"]:
        with pytest.raises(kits.KitError):
            kits.render("netdiag", c, {"url": bad})
    assert kits.render("netdiag", c, {"url": "https://hihilabs.xyz/"}).endswith("https://hihilabs.xyz/")


def test_netdiag_triage_renders_and_parses_with_and_without_service():
    import subprocess
    c = _cmd(_netdiag(), "triage")
    for args in ({}, {"service": "hihilabs.xyz"}):
        line = kits.render("netdiag", c, args)
        assert "%{http_code}" in line and "${gw:-none}" in line
        assert subprocess.run(["bash", "-n", "-c", line]).returncode == 0
    assert "svc=hihilabs.xyz" in kits.render("netdiag", c, {"service": "hihilabs.xyz"})


# ---- server and resources: fixed command lines, looked at before they are trusted ----
def _kit_named(name):
    return kits.load_kit(os.path.join(ROOT, "kits", f"{name}.json"))


def test_server_and_resources_only_look_apart_from_the_one_restart():
    assert all(c["mode"] == "read" for c in _kit_named("resources")["commands"])
    writes = [c for c in _kit_named("server")["commands"] if c["mode"] == "write"]
    assert [c["name"] for c in writes] == ["restart_service"] and not writes[0].get("verified")
    for kit in ("server", "resources", "forge"):
        for c in _kit_named(kit)["commands"]:
            if c["mode"] == "read":                       # a look never removes, installs or restarts
                assert not re.search(r"\b(apt(-get)? (install|upgrade|remove)|dnf (install|upgrade|remove)|"
                                     r"systemctl (restart|stop|start|reload|enable|disable)|docker (rm|stop|restart|kill)|"
                                     r"mkfs)\b|(?<![/-])\b(shutdown|reboot)\b(?![-.])", c["run"]), (kit, c["name"])


def test_commands_about_the_machine_itself_are_marked_so_a_container_leaves_them_off():
    host = {c["name"] for k in ("server", "resources") for c in _kit_named(k)["commands"] if c.get("host")}
    assert {"about", "services", "errors", "updates", "cron", "certs", "tailscale",
            "top", "gpu_users", "disks", "temps", "array", "pressure", "network"} <= host
    assert not {"last_written", "big_folders", "containers"} & host     # a path or Docker: the same from inside


@pytest.mark.parametrize("kit,cmd,args", [
    ("server", "services", {"unit": "nginx; rm -rf /"}), ("server", "services", {"unit": "-h"}),
    ("server", "services", {"unit": "$(id)"}), ("server", "last_written", {"path": "relative/dir"}),
    ("server", "last_written", {"path": "/tmp/$(id)"}), ("server", "certs", {"path": "/etc/ssl; id"}),
    ("server", "errors", {"hours": 9999}), ("resources", "big_folders", {"path": "/var `id`"}),
    ("resources", "top", {"by": "disk"}), ("resources", "top", {"count": 0}),
    ("forge", "pulls", {"repo": "../../etc"}), ("forge", "pulls", {"repo": "acme/app?x=1"}),
    ("forge", "pull", {"number": "7; id"}), ("forge", "checks", {"ref": "main && id"}),
    ("forge", "commits", {"branch": "-x"}),
])
def test_bad_values_never_reach_a_shell(kit, cmd, args):
    with pytest.raises(kits.KitError):
        kits.render(kit, _cmd(_kit_named(kit), cmd), args)


def test_a_services_question_renders_one_plain_line_per_value():
    line = kits.render("server", _cmd(_kit_named("server"), "services"), {"unit": "backup.timer", "lines": 5})
    assert "unit=backup.timer\n" in line and "journalctl -u \"$unit\" -n 5 " in line
    assert "unit=\n" in kits.render("server", _cmd(_kit_named("server"), "services"), {})


def test_the_looks_run_here_and_say_something(tmp_path):
    """Run the ones that need nothing special, for real, on whatever machine the tests are on."""
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "dump.sql").write_text("x" * 2048)
    for kit, cmd, args, want in (
            ("server", "about", {}, "Kernel:"), ("server", "cron", {}, "Crontab of"),
            ("server", "last_written", {"path": str(tmp_path)}, "dump.sql"),
            ("server", "last_written", {"path": str(tmp_path / "a" / "none")}, "No such folder"),
            ("resources", "top", {"by": "memory", "count": 3}, "PROGRAM"),
            ("resources", "big_folders", {"path": str(tmp_path)}, "Total "),
            ("resources", "array", {}, ""), ("resources", "temps", {}, "")):
        line = kits.render(kit, _cmd(_kit_named(kit), cmd), args)
        p = subprocess.run(["bash", "-c", line], capture_output=True, text=True, timeout=60)
        assert want in p.stdout and (p.stdout.strip() or p.returncode == 0), (kit, cmd, p.stdout, p.stderr)
        assert "syntax error" not in p.stderr and "command not found" not in p.stderr, (kit, cmd, p.stderr)


def test_cron_hides_what_looks_like_a_key():
    line = kits.render("server", _cmd(_kit_named("server"), "cron"), {})
    hide = line.split("\n")[0] + "\nprintf '%s\\n' \"$1\" | hide"
    for raw, gone in (("0 3 * * * API_TOKEN=abc123 /usr/bin/job", "abc123"), ("5 * * * * curl https://bob:hunter2@example.com/x", "hunter2"),
                      ("1 1 * * * job --password s3cret", "s3cret")):
        out = subprocess.run(["bash", "-c", hide, "bash", raw], capture_output=True, text=True).stdout
        assert gone not in out and "[hidden]" in out, out


# ---- stand-in programs: what the kits make of mdcmd, smartctl and nvidia-smi ----
def _with_fakes(tmp_path, programs, kit, cmd, args=None):
    """Run a kit command with small scripts on PATH standing in for programs CI doesn't have."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, script in programs.items():
        f = bin_dir / name
        f.write_text("#!/bin/bash\n" + script)
        f.chmod(0o755)
    line = kits.render(kit, _cmd(_kit_named(kit), cmd), args or {})
    p = subprocess.run(["bash", "-c", line], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"})
    assert "syntax error" not in p.stderr, p.stderr
    return p.stdout


MD_OK = """mdState=STARTED
sbSynced=1797951953
sbSynced2=1798168098
sbSyncErrs=0
mdNumDisks=4
mdNumDisabled=1
mdNumInvalid=1
mdResyncAction=check P
mdResyncSize=1000
mdResyncPos=0
mdResyncCorr=0
diskId.0=PARITY-SERIAL
rdevStatus.0=DISK_OK
rdevName.0=sda
rdevNumErrors.0=0
diskId.1=DATA1-SERIAL
rdevStatus.1=DISK_OK
rdevName.1=sde
rdevNumErrors.1=0
diskId.4=
rdevStatus.4=DISK_NP
rdevName.4=
diskId.29=
rdevStatus.29=DISK_NP_DSBL
rdevName.29=
"""


def test_unraid_array_counts_real_drives_not_the_empty_second_parity_slot(tmp_path):
    """Unraid reports mdNumDisabled=1 for a second parity slot nobody ever filled. Seen on a
    healthy four-drive array: the summary must not call that a disabled drive."""
    out = _with_fakes(tmp_path, {"mdcmd": f"cat <<'X'\n{MD_OK}X\n"}, "resources", "array")
    assert "Unraid array: STARTED, 2 drives, all present and OK" in out and "PROBLEM" not in out
    assert "Last parity check finished 20" in out and "with 0 errors" in out


def test_unraid_array_names_a_disabled_or_missing_drive_and_a_running_check(tmp_path):
    sick = (MD_OK.replace("rdevStatus.1=DISK_OK", "rdevStatus.1=DISK_DSBL").replace("rdevNumErrors.0=0", "rdevNumErrors.0=12")
            .replace("mdResyncPos=0", "mdResyncPos=250").replace("mdResyncCorr=0", "mdResyncCorr=3")
            + "diskId.2=DATA2-SERIAL\nrdevStatus.2=DISK_NP_DSBL\nrdevName.2=\n")
    out = _with_fakes(tmp_path, {"mdcmd": f"cat <<'X'\n{sick}X\n"}, "resources", "array")
    assert "PROBLEM slot 1 (sde): DISK_DSBL" in out and "PROBLEM slot 2 (drive missing): DISK_NP_DSBL" in out
    assert "slot 0 (sda): 12 read or write errors" in out
    assert "Parity work running now (check P): 25.0% done, 3 corrections so far" in out


SMART_ATA = """SMART overall-health self-assessment test result: PASSED
  5 Reallocated_Sector_Ct   0x0033   100   100   010    Pre-fail  Always       -       4
  9 Power_On_Hours          0x0032   078   078   000    Old_age   Always       -       19481
187 Reported_Uncorrect      0x0032   080   080   000    Old_age   Always       -       20
194 Temperature_Celsius     0x0022   026   045   000    Old_age   Always       -       26 (0 19 0 0 0)
197 Current_Pending_Sector  0x0012   100   100   000    Old_age   Always       -       1
"""
SMART_NVME = """SMART overall-health self-assessment test result: PASSED
Temperature:                        37 Celsius
Percentage Used:                    57%
Power On Hours:                     8,238
Media and Data Integrity Errors:    0
"""


def test_disks_reads_health_per_drive_and_leaves_sleeping_ones_asleep(tmp_path):
    fakes = {
        "lsblk": "printf 'sda 14.6T 1 sata disk ST16000\\nsdb 14.6T 1 sata disk ST16000\\nnvme0n1 931.5G 0 nvme disk KINGSTON\\nsdg 29.1G 1 usb disk Stick\\nloop0 1G 0 - loop -\\n'",
        "smartctl": f"""printf '%s\\n' "$*" >> {tmp_path}/smart.calls
case "$*" in *sdb) echo "Device is in STANDBY mode, exit(2)"; exit 2;; *nvme0n1) cat <<'X'
{SMART_NVME}X
;; *sdg) echo "Unknown USB bridge"; exit 1;; *) cat <<'X'
{SMART_ATA}X
;; esac"""}
    out = _with_fakes(tmp_path, fakes, "resources", "disks")
    assert "sda  14.6T  spinning  ST16000: PASSED  26 C  19481 hours  moved sectors 4, waiting to be moved 1, unreadable reads 20" in out
    assert "sdb  14.6T  ST16000: asleep (not woken)" in out
    assert "nvme0n1  931.5G  solid-state  KINGSTON: PASSED  37 C  8238 hours" in out and "worn 57%" in out
    assert "sdg  29.1G  spinning  Stick: no health reading" in out and "loop0" not in out
    assert all(c.startswith("-n standby ") for c in (tmp_path / "smart.calls").read_text().splitlines())


def test_gpu_users_puts_each_program_under_its_own_card(tmp_path):
    fakes = {"nvidia-smi": """case "$*" in *query-gpu*) printf '0, GPU-aaa, RTX A, 10994, 16311, 99, 45.22\\n1, GPU-bbb, RTX B, 0, 16311, 0, 28\\n';;
*query-compute-apps*) printf 'GPU-aaa, 999991, 4484, /usr/bin/python3\\nGPU-aaa, 999992, 5632, /opt/llama-server\\n';; esac""",
             "docker": "exit 0"}
    out = _with_fakes(tmp_path, fakes, "resources", "gpu_users")
    a, b = out.split("GPU 1:")
    assert "GPU 0: RTX A  10994 of 16311 MiB  load 99%  45 C" in a
    assert "4484 MiB  python3  pid 999991" in a and "5632 MiB  llama-server  pid 999992" in a
    assert "RTX B  0 of 16311 MiB" in b and "(no program is holding memory on it)" in b


def test_containers_and_services_answer_plainly_when_the_program_says_no(tmp_path):
    out = _with_fakes(tmp_path, {"docker": "echo 'permission denied' >&2; exit 1"}, "resources", "containers")
    assert "Docker did not answer: permission denied" in out
    stats = "printf 'web\\t3.23%%\\t257MiB / 1GiB\\t25.18%%\\t24MB / 12MB\\t317MB / 0B\\ndb\\t88.80%%\\t548MiB / 2GiB\\t0.43%%\\t1GB / 2GB\\t3GB / 4MB\\n'"
    by_cpu = _with_fakes(tmp_path, {"docker": stats}, "resources", "containers")
    assert by_cpu.index("db ") < by_cpu.index("web ")
    by_mem = _with_fakes(tmp_path, {"docker": stats}, "resources", "containers", {"by": "memory"})
    assert by_mem.index("web ") < by_mem.index("db ")
    fake_systemctl = """case "$*" in *--failed*) echo 'backup.service loaded failed failed Nightly backup';; *auto-restart*) ;; *running*) printf 'a.service\\nb.service\\n';; esac"""
    out = _with_fakes(tmp_path, {"systemctl": fake_systemctl}, "server", "services")
    assert "Failed: 1" in out and "backup.service  failed" in out and "Running: 2 services" in out


def test_on_another_machine_the_looks_need_no_yes_and_the_changes_do():
    """gui.LOOK_TOOLS is what the window lets Loyd use on a connected machine without asking.
    A new kit command is sorted by its mode here, so the pattern can't drift from the kits."""
    import gui
    for kit in ("forge", "server", "resources"):
        for c in _kit_named(kit)["commands"]:
            name = f"{kit}_{c['name']}"
            assert bool(gui.LOOK_TOOLS.match(name)) == (c["mode"] == "read"), name
