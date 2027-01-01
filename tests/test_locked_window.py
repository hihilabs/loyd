"""Rooms in the Hi Hi window (gui/locked.js): its crypto against the boards' test vectors
(tests/locked-vectors.json, copied from hihi.labs apps/ideas), and its room layout. The whole
round trip with the phone's code runs by hand: see tests/locked_window.js."""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _node():
    node = shutil.which("node")
    if not node:
        return None
    out = subprocess.run([node, "-e", "process.stdout.write(process.versions.node)"], capture_output=True, text=True)
    return node if out.returncode == 0 and int(out.stdout.split(".")[0]) >= 20 else None


@pytest.mark.skipif(_node() is None, reason="needs Node 20 or newer (WebCrypto X25519 and Ed25519)")
def test_the_window_opens_what_the_phone_seals():
    out = subprocess.run([_node(), os.path.join(ROOT, "tests", "locked_window.js"),
                          os.path.join(ROOT, "tests", "locked-vectors.json")], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "FAILED" not in out.stdout and out.stdout.strip().endswith("passed")


def test_the_page_loads_the_rooms_code():
    with open(os.path.join(ROOT, "gui", "index.html")) as f:
        page = f.read()
    assert page.index('src="locked.js"') < page.index('src="app.js"')      # ready before the Ideas page asks
    assert 'href="locked.css"' in page
