"""Loyds near this one (nearby.py): which machines are yours, which are somebody else's, what a
knock must hear before a machine counts as a Loyd, and who is told."""
import http.server
import json
import os
import socket
import ssl
import subprocess
import threading

import pytest

from test_gui import Window, server, owner  # noqa: F401  (fixtures)
from test_boards import call, _phone

import nearby

STATUS = {
    "Self": {"HostName": "binsky-box", "DNSName": "binsky-box.tail1.ts.net.", "UserID": 7, "TailscaleIPs": ["100.64.0.1", "fd7a::1"],
             "Online": True},
    "Peer": {
        "k1": {"HostName": "Tokyo7", "DNSName": "tokyo7.tail1.ts.net.", "UserID": 7, "TailscaleIPs": ["100.64.0.2"], "Online": True},
        "k2": {"HostName": "pixel", "DNSName": "pixel.tail1.ts.net.", "UserID": 7, "TailscaleIPs": ["100.64.0.3"], "Online": True},
        "k3": {"HostName": "laptop", "DNSName": "msi.tail1.ts.net.", "UserID": 7, "TailscaleIPs": ["100.64.0.4"], "Online": False},
        "k4": {"HostName": "dex", "DNSName": "dexbox.tail9.ts.net.", "UserID": 9, "TailscaleIPs": ["100.64.0.5"], "Online": True},
        "k5": {"HostName": "geoff-pc", "DNSName": "geoff-pc.tail1.ts.net.", "UserID": 8, "TailscaleIPs": ["100.64.0.6"], "Online": True},
        "k6": {"HostName": "nas", "DNSName": "nas.tail1.ts.net.", "UserID": 99, "Tags": ["tag:server"], "TailscaleIPs": ["100.64.0.7"],
               "Online": True},
        "k7": {"HostName": "friend-phone", "DNSName": "fp.tail9.ts.net.", "UserID": 9, "TailscaleIPs": ["100.64.0.8"], "Online": True,
               "ShareeNode": True},
    },
    "User": {"7": {"LoginName": "binsky@example.com", "DisplayName": "binsky"},
             "8": {"LoginName": "geoff@example.com", "DisplayName": ""},
             "9": {"LoginName": "dexter@example.com", "DisplayName": "Michael Dexter", "ProfilePicURL": "https://x/y.png"}},
    "CurrentTailnet": {"Name": "secret-name"},
}


def test_slim_keeps_names_and_addresses_only():
    got = nearby.slim(STATUS)
    assert set(got) == {"Self", "Peer", "User"} and len(got["Peer"]) == 7
    assert got["User"]["9"] == {"LoginName": "dexter@example.com", "DisplayName": "Michael Dexter"}
    assert nearby.slim({"Peer": {}}) is None and nearby.slim("no") is None


def test_machines_says_whose_each_one_is_and_skips_what_is_off():
    by = {m["short"]: m for m in nearby.machines(nearby.slim(STATUS))}
    assert list(by) == ["binsky-box", "tokyo7", "pixel", "dexbox", "geoff-pc", "nas"]       # not the one that is off,
    assert by["tokyo7"] == {"dns": "tokyo7.tail1.ts.net", "ip": "100.64.0.2", "short": "tokyo7",  # not a sharee's device
                            "mine": True, "owner": ""}
    assert by["binsky-box"]["ip"] == "100.64.0.1"
    assert (by["dexbox"]["mine"], by["dexbox"]["owner"]) == (False, "Michael Dexter")       # shared with me
    assert (by["geoff-pc"]["mine"], by["geoff-pc"]["owner"]) == (False, "geoff@example.com")  # same tailnet, another person
    assert by["nas"]["mine"] is True                                                        # my tagged machine


def test_ports_are_the_usual_ones_and_this_loyds_own(monkeypatch):
    assert nearby.ports() == [8849, 443]
    assert nearby.ports("https://tokyo7.tail1.ts.net:8931/") == [8849, 443, 8931]
    assert nearby.ports("https://binsky-box.tail1.ts.net/") == [8849, 443]
    monkeypatch.setenv("LOYD_NEARBY_PORTS", "9000, junk, 70000, 9000")
    assert nearby.ports() == [9000]


def test_look_lists_loyds_and_tells_two_on_one_machine_apart():
    answers = {("tokyo7.tail1.ts.net", 8849): {"asks": True, "signin": True},
               ("tokyo7.tail1.ts.net", 8931): {"asks": True, "signin": False},
               ("dexbox.tail9.ts.net", 443): {"asks": False, "signin": False}}
    asked = []

    def knocker(dns, ip, port):
        asked.append((dns, ip, port))
        return answers.get((dns, port))
    got = nearby.look(nearby.slim(STATUS), "https://tokyo7.tail1.ts.net:8931/", knocker)
    assert ("dexbox.tail9.ts.net", "100.64.0.5", 443) in asked and len(asked) == 6 * 3
    assert [(f["address"], f["name"], f["mine"], f["owner"]) for f in got] == [
        ("https://tokyo7.tail1.ts.net:8849/", "tokyo7:8849", True, ""),
        ("https://tokyo7.tail1.ts.net:8931/", "tokyo7:8931", True, ""),
        ("https://dexbox.tail9.ts.net/", "dexbox", False, "Michael Dexter")]


@pytest.fixture
def https_loyd(tmp_path):
    """Something that answers https on 127.0.0.1 with a certificate for a ts.net name."""
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt),
                    "-days", "2", "-subj", "/CN=box.tail1.ts.net", "-addext", "subjectAltName=DNS:box.tail1.ts.net"],
                   check=True, capture_output=True)
    said = {"body": json.dumps({"app": None, "asks": True, "tailscale": False}), "status": 200}

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            raw = said["body"].encode()
            self.send_response(said["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(crt), str(key))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    yield srv.server_address[1], str(crt), said
    srv.shutdown()


def test_a_knock_hears_a_loyd_by_its_address_and_checks_the_name(https_loyd, monkeypatch):
    port, crt, said = https_loyd
    real = ssl.create_default_context
    monkeypatch.setattr(ssl, "create_default_context", lambda: real(cafile=crt))
    assert nearby.knock("box.tail1.ts.net", "127.0.0.1", port) == {"asks": True, "signin": False}
    assert nearby.knock("other.tail1.ts.net", "127.0.0.1", port) is None          # the certificate is for another name
    said["body"] = json.dumps({"hello": "a web page that isn't Loyd"})
    assert nearby.knock("box.tail1.ts.net", "127.0.0.1", port) is None
    said["body"] = json.dumps({"app": {"version": "0.29"}})                       # a Loyd from before asks
    assert nearby.knock("box.tail1.ts.net", "127.0.0.1", port) == {"asks": False, "signin": False}
    said["status"] = 404
    assert nearby.knock("box.tail1.ts.net", "127.0.0.1", port) is None
    monkeypatch.setattr(ssl, "create_default_context", real)
    assert nearby.knock("box.tail1.ts.net", "127.0.0.1", port) is None            # a certificate nobody vouches for
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    assert nearby.knock("box.tail1.ts.net", "127.0.0.1", closed.getsockname()[1], timeout=0.5) is None
    closed.close()


def test_the_helper_hands_over_the_list(tmp_path, monkeypatch):
    path = str(tmp_path / "h.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(path)
    srv.listen(1)

    def serve():
        c, _ = srv.accept()
        assert json.loads(c.makefile("rb").readline()) == {"op": "tailnet"}
        c.sendall(json.dumps({"tailnet": nearby.slim(STATUS)}).encode() + b"\n")
        c.close()
    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setenv("LOYD_GUI_HELPERS", path)
    assert nearby.tailnet()["Self"]["DNSName"] == "binsky-box.tail1.ts.net."
    monkeypatch.setenv("LOYD_NEARBY", "off")
    assert nearby.tailnet() is None
    srv.close()


def _fresh(monkeypatch):
    monkeypatch.setattr(nearby, "_kept", {"at": 0.0, "value": None})


def test_only_the_people_who_run_this_loyd_are_told_and_it_lists_itself(server, owner, monkeypatch, tmp_path):
    _fresh(monkeypatch)
    monkeypatch.delenv("LOYD_GUI_HELPERS", raising=False)
    monkeypatch.setattr(nearby.shutil, "which", lambda name: None)
    assert call(server, "GET", "nearby")[0] == 401
    mine = _phone(server, owner)
    assert call(server, "GET", "nearby", headers=mine) == (200, {"loyds": [], "tailscale": False})
    _fresh(monkeypatch)
    with open(tmp_path / "gui-url.json", "w") as f:
        json.dump({"url": "https://binsky-box.tail1.ts.net:8849"}, f)
    monkeypatch.setattr(nearby, "tailnet", lambda: nearby.slim(STATUS))
    monkeypatch.setattr(nearby, "knock", lambda dns, ip, port: {"asks": True, "signin": True}
                        if (dns, port) in (("tokyo7.tail1.ts.net", 8849), ("dexbox.tail9.ts.net", 443)) else None)
    st, got = call(server, "GET", "nearby", headers=mine)
    assert st == 200 and got["tailscale"] is True
    assert [(f["name"], f["here"], f["mine"], f["owner"]) for f in got["loyds"]] == [
        ("binsky-box", True, True, ""), ("tokyo7", False, True, ""), ("dexbox", False, False, "Michael Dexter")]
    monkeypatch.setattr(nearby, "tailnet", lambda: None)
    assert call(server, "GET", "nearby", headers=mine)[1] == got                            # kept for two minutes


def test_a_hosted_copy_says_nothing_about_its_host(monkeypatch):
    import tools
    monkeypatch.setattr(tools, "HOSTED", True)
    monkeypatch.setattr(nearby, "_from_helper", lambda: nearby.slim(STATUS))
    assert nearby.tailnet() is None
    monkeypatch.setenv("LOYD_HOSTED_HELPERS", "on")
    assert nearby.tailnet() is not None
