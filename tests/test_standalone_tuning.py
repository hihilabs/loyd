"""Standalone tuning (Binsky-Box self-test, 2026-12-26): 16K context, no tools that can only
fail, and the NVIDIA card through CDI when Docker offers it."""
import json
import os
import subprocess
import sys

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
