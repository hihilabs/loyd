"""deploy/standalone/gpu.sh: which graphics card the model uses, from fake lspci/docker/devices."""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GPU = os.path.join(ROOT, "deploy", "standalone", "gpu.sh")
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="no bash")

IGPU = "00:02.0 VGA compatible controller [0300]: Intel Corporation Alder Lake-P GT2 [Iris Xe Graphics] [8086:46a6] (rev 0c)"
RADEON = "03:00.0 VGA compatible controller [0300]: Advanced Micro Devices, Inc. [AMD/ATI] Navi 31 [Radeon RX 7900 XTX] [1002:744c] (rev c8)"
ARC = "03:00.0 VGA compatible controller [0300]: Intel Corporation DG2 [Arc A770] [8086:56a0] (rev 08)"


def run(tmp_path, cards, runtimes='{"runc":{}}', dri=True, kfd=False, env=None, *args):
    bin_ = tmp_path / "bin"
    dev = tmp_path / "dev"
    bin_.mkdir(exist_ok=True)
    dev.mkdir(exist_ok=True)
    (bin_ / "lspci").write_text("#!/bin/sh\ncat <<'X'\n" + "\n".join(cards) + "\nX\n")
    (bin_ / "docker").write_text("#!/bin/sh\necho '" + runtimes + "'\n")
    for f in ("lspci", "docker"):
        os.chmod(bin_ / f, 0o755)
    if dri:
        (dev / "dri").mkdir(exist_ok=True)
    if kfd:
        (dev / "kfd").touch()
    e = {"PATH": f"{bin_}:/usr/bin:/bin", "GPU_DEV": str(dev), **(env or {})}
    out = {}
    for what in ("kind", "name", "files"):
        out[what] = subprocess.run(["bash", GPU, what], env=e, capture_output=True, text=True,
                                   check=True).stdout.strip()
    return out


def test_nvidia_when_docker_has_its_runtime(tmp_path):
    r = run(tmp_path, [IGPU], runtimes='{"nvidia":{},"runc":{}}')
    assert r["kind"] == "nvidia" and r["files"] == "docker-compose.yml:compose.gpu.yml"


def test_amd_uses_rocm_with_kfd_and_vulkan_without(tmp_path):
    (tmp_path / "a").mkdir()
    with_rocm = run(tmp_path / "a", [IGPU, RADEON], kfd=True)
    assert with_rocm == {"kind": "amd", "name": "AMD Radeon RX 7900 XTX",
                         "files": "docker-compose.yml:compose.amd.yml"}
    (tmp_path / "b").mkdir()
    without = run(tmp_path / "b", [RADEON])
    assert without["kind"] == "vulkan" and without["files"] == "docker-compose.yml:compose.vulkan.yml"


def test_intel_arc_uses_vulkan_but_built_in_graphics_stays_on_cpu(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert run(tmp_path / "a", [IGPU, ARC])["name"] == "Intel Arc A770"
    assert run(tmp_path / "a", [IGPU, ARC])["kind"] == "vulkan"
    assert run(tmp_path / "b", [IGPU]) == {"kind": "cpu", "name": "", "files": ""}


def test_no_dri_means_cpu_and_override_wins(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert run(tmp_path / "a", [RADEON], dri=False)["kind"] == "cpu"
    assert run(tmp_path / "b", [RADEON], kfd=True, env={"LOYD_GPU": "cpu"})["kind"] == "cpu"


def test_compose_files_exist():
    d = os.path.dirname(GPU)
    for f in ("compose.gpu.yml", "compose.amd.yml", "compose.vulkan.yml"):
        assert os.path.exists(os.path.join(d, f))
