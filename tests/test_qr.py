"""The QR codes in the invite wizard (gui/qr.js) are drawn in the window, because the link is a secret.
What they should be was made once with the Python package qrcode 8 (byte mode, level L, each of the 8 masks)."""
import hashlib
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOM = ("https://binsky-box.tail1234.ts.net:8849/#j=6b0c1d6e-0f3a-4a57-9d0a-3f6f3c1f0a12&k=" + "Ab3_-xYz" * 5 + "Qw1&f="
        + "0123456789abcdef" * 4)
SHARE = "https://login.tailscale.com/admin/invite/abcDEF123"
WANT = {
    ROOM: ["088787f09f034267", "4efe8f0c98f826e3", "e9c184443ff873d2", "21486e38771e9b93",
           "6f0570c39259c259", "ad81c756dd2aa020", "42cc0375c13dc7e6", "afbbf92173c952b4"],
    SHARE: ["634327017d9063a7", "695bf5e8e29cb549", "6a0490069dc780fb", "5ae6efb08cb4322b",
           "60e760e465702d3c", "d5fc8ed8f5551450", "8ecdf0627c5c8890", "239f9bcb92cd316b"],
}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_codes_match_a_known_good_encoder():
    js = ("const q = require(process.argv[1]); const say = m => m.map(r => r.map(x => x ? 1 : 0).join('')).join('\\n');"
          "console.log(JSON.stringify(JSON.parse(process.argv[2]).map(t => [...Array(8).keys()].map(m => say(q.matrix(t, m))).concat(say(q.matrix(t))))))")
    out = subprocess.run(["node", "-e", js, os.path.join(ROOT, "gui", "qr.js"), json.dumps(list(WANT))],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    for (text, want), got in zip(WANT.items(), json.loads(out.stdout)):
        sums = [hashlib.sha256(m.encode()).hexdigest()[:16] for m in got]
        assert sums[:8] == want
        assert sums[8] in want                              # left alone, it picks one of the eight


def test_the_link_is_never_sent_away_to_be_drawn():
    with open(os.path.join(ROOT, "gui", "qr.js")) as f:
        code = f.read()
    assert not any(w in code for w in ("fetch(", "XMLHttpRequest", "new Image", ".src"))
    with open(os.path.join(ROOT, "gui", "index.html")) as f:
        page = f.read()
    assert page.index('src="qr.js"') < page.index('src="locked.js"')
