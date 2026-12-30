"""Loyd plays Lysergic: synth.py in the container, deploy/desktop/hihi-synth on the computer.
The synth is faked: an MCP server that keeps controls, a rack, checkpoints and a pattern."""
import copy
import http.server
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading

import pytest

import synth

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_loader = importlib.machinery.SourceFileLoader("hihi_synth", os.path.join(ROOT, "deploy", "desktop", "hihi-synth"))
relay = importlib.util.module_from_spec(importlib.util.spec_from_loader("hihi_synth", _loader))
_was, sys.dont_write_bytecode = sys.dont_write_bytecode, True     # deploy/desktop holds files only
_loader.exec_module(relay)
sys.dont_write_bytecode = _was

TOKEN = "t0ken-for-tests"
NAMES = {"cutoff": "Cutoff", "resonance": "Resonance", "envmod": "Env Mod", "decay": "Decay", "volume": "Volume",
         "seqbpm": "BPM (no host)", "seqon": "Sequencer On", "revsize": "Reverb Size", "revmix": "Reverb Mix",
         "revmix4": "Reverb Mix FX2", "revmix2": "Reverb Mix 2", "delaymod4": "Delay Mod x4", "delaymix": "Delay Mix"}


class Synth:
    def __init__(self):
        self.live = {"v": {k: 0.0 for k in NAMES}, "rack": {1: [], 2: []}, "notes": 0}
        self.live["v"].update(cutoff=620.0, seqbpm=138.0)
        self.points, self.calls, self.may_play, self.saved, self.break_rack = {}, [], True, [], False

    def tool(self, name, a):
        self.calls.append(name)
        v = self.live["v"]
        if name == "get_parameters":
            return {"parameters": [{"id": p, "name": NAMES[p], "value": f"{v[p]:.2f}", "number": v[p],
                                    "range": {"min": 0, "max": 1000}} for p in a["params"]]}
        if name == "search_parameters":
            return {"parameters": [{"id": p, "name": n, "value": f"{v[p]:.2f}", "range": {"min": 0, "max": 100}}
                                   for p, n in NAMES.items() if a["query"].lower() in n.lower()]}
        if name == "set_parameters":
            out = []
            for c in a["changes"]:
                if c["param"] not in v:
                    return {"error": f"no parameter '{c['param']}'"}
                new = {"on": 1.0, "off": 0.0}.get(c["value"], c["value"])
                out.append({"id": c["param"], "before": f"{v[c['param']]:.2f}", "after": f"{float(new):.2f}"})
                if not a.get("dry_run"):
                    v[c["param"]] = float(new)
            return {"changes": out}
        if name == "edit_fx_rack":
            if self.break_rack:
                return {"error": "the rack is jammed"}
            chain = self.live["rack"][a["rack"]]
            for op in a.get("ops", []):
                have = [m for m in chain if (m["module"], m["instance"]) == (op["module"], op["instance"])]
                if not have and not op.get("add"):
                    return {"error": "add it first"}
                if have:
                    have[0]["power"] = op["power"]
                else:
                    chain.append({"module": op["module"], "instance": op["instance"], "power": op["power"]})
            return {"racks": [{"rack": a["rack"], "chain": chain}]}
        if name == "checkpoint":
            if a["op"] == "save":
                self.points[a["name"]] = copy.deepcopy(self.live)
            elif a["name"] not in self.points:
                return {"error": "no such checkpoint"}
            elif a["op"] == "restore":
                tempo = v["seqbpm"]                     # the real one leaves the tempo alone too
                self.live = copy.deepcopy(self.points[a["name"]])
                self.live["v"]["seqbpm"] = tempo
            else:
                del self.points[a["name"]]
            return {"ok": True}
        if name == "describe_patch":
            return {"preset": "INIT", "fx": [{"rack": r, "chain": c} for r, c in self.live["rack"].items()],
                    "sequencer": {"patterns": [{"which": "A", "notes": self.live["notes"]}]}}
        if name == "list_presets":
            every = ["ACID/Chrome Squelch", "ACID/Neon 303", "BASS/Neon 303", "PAD/Slow Glass"]
            hit = [h for h in every if a["query"].lower() in h.lower()]
            return {"presets": [{"handle": h} for h in hit], "total": len(hit)}
        if name == "load_preset":
            return {"loaded": a["handle"]}
        if name == "generate_pattern":
            self.live["notes"] = 2
            return {"patterns": [{"which": "A", "step_list": [
                {"gate": "note", "note": "C2", "accent": True}, {"gate": "rest", "note": "C2"},
                {"gate": "note", "note": "D2", "slide": True}]}]}
        if name == "get_capabilities":
            return {"may_play_notes": self.may_play}
        if name == "save_preset":
            self.saved.append(a)
            return {"handle": f"{a['category']}/{a['name']}"}
        if name == "stop_all_notes":
            return {}
        return {"error": f"the relay should not call {name}"}


@pytest.fixture
def lysergic(tmp_path, monkeypatch):
    fake = Synth()

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                self.send_response(401)
                self.end_headers()
                return
            out = b""
            if "id" in req:
                res = {}
                if req["method"] == "tools/call":
                    got = fake.tool(req["params"]["name"], req["params"]["arguments"])
                    res = {"content": [{"type": "text", "text": json.dumps(got)}]}
                out = json.dumps({"jsonrpc": "2.0", "id": 1, "result": res}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    conf = tmp_path / "mcp.settings"

    def settings(enabled=1, token=TOKEN, port=srv.server_port):
        conf.write_text(f'<PROPERTIES>\n  <VALUE name="mcp.enabled" val="{enabled}"/>\n'
                        f'  <VALUE name="mcp.port" val="{port}"/>\n  <VALUE name="mcp.token" val="{token}"/>\n</PROPERTIES>')
    settings()
    fake.settings = settings
    monkeypatch.setenv("HIHI_LYSERGIC_SETTINGS", str(conf))
    monkeypatch.setattr(relay, "_points", [])
    with tempfile.TemporaryDirectory(prefix="hs") as d:       # a socket path has to stay short
        path = os.path.join(d, "s.sock")
        monkeypatch.setenv("LOYD_SYNTH_SOCKET", path)
        door = relay.listen(path)
        assert os.stat(path).st_mode & 0o077 == 0
        threading.Thread(target=door.serve_forever, daemon=True).start()
        yield fake
        door.shutdown()
        door.server_close()
    srv.shutdown()
    srv.server_close()


def put(*pairs):
    return synth.call("synth_set", {"changes": [{"param": p, "value": v} for p, v in pairs]})


def test_a_change_says_before_and_after_and_touches_nothing_else(lysergic):
    said = put(("cutoff", 300))
    assert "cutoff 620.00 -> 300.00" in said
    assert lysergic.live["v"]["cutoff"] == 300 and lysergic.live["rack"] == {1: [], 2: []}


def test_more_and_less_start_from_where_the_control_is(lysergic):
    turn = lambda by: synth.call("synth_set", {"changes": [{"param": "cutoff", "by": by}]})
    assert "cutoff 620.00 -> 520.00" in turn(-100)
    assert "cutoff 520.00 -> 1000.00" in turn(9999)             # stops at the end of its range
    assert "by must be a number" in turn("lots")
    both = synth.call("synth_set", {"changes": [{"param": "cutoff", "by": 1, "value": 2}]})
    assert both.startswith("ERROR: changes must be")


def test_an_effect_is_switched_on_with_its_control(lysergic):
    said = put(("revmix", 50))
    assert "switched the reverb on" in said and "can't be heard" not in said
    assert lysergic.live["rack"][1] == [{"module": "reverb", "instance": 1, "power": True}]
    assert "switched" not in put(("revmix", 60))              # already on
    lysergic.live["rack"][1][0]["power"] = False
    assert "switched the reverb on" in put(("revmix", 40)) and lysergic.live["rack"][1][0]["power"]


def test_an_effect_that_still_cannot_be_heard_is_said(lysergic):
    assert "revmix is 0" in put(("revsize", 90))


def test_copies_of_an_effect_go_to_their_own_place(lysergic):
    put(("revmix2", 30))
    put(("revmix4", 30))
    assert lysergic.live["rack"] == {1: [{"module": "reverb", "instance": 2, "power": True}],
                                     2: [{"module": "reverb", "instance": 1, "power": True}]}


@pytest.mark.parametrize("pid,name,want", [
    ("delaymod4", "Delay Mod x4", ("delay", 1, 1)), ("fxdrive5", "FX Drive 2 FX2", ("shaper", 2, 2)),
    ("filtermorph", "Filter Morph", None), ("o1samplerev", "Osc1 Sample Reverse", None), ("seqbpm", "BPM (no host)", None),
    ("compmix3", "Comp Mix 3", ("comp", 1, 3))])
def test_which_effect_a_control_belongs_to(pid, name, want):
    assert relay.effect_of(pid, name) == want


def test_undo_puts_back_sound_effects_and_tempo(lysergic):
    before = copy.deepcopy(lysergic.live)
    put(("seqbpm", 124), ("revmix", 50))
    put(("cutoff", 100))
    assert "Undone: set cutoff" in synth.call("synth_undo", {})
    assert lysergic.live["v"]["seqbpm"] == 124 and lysergic.live["v"]["cutoff"] == 620
    synth.call("synth_undo", {})
    assert lysergic.live == before
    assert synth.call("synth_undo", {}).startswith("Nothing to undo") and lysergic.points == {}


def test_a_bad_change_changes_nothing(lysergic):
    before = copy.deepcopy(lysergic.live)
    assert put(("cutoff", 300), ("wobble", 5)).startswith("ERROR: Lysergic: no parameter 'wobble'")
    assert lysergic.live == before and lysergic.points == {}
    assert synth.call("synth_set", {"changes": "darker"}).startswith("ERROR: changes must be a list")


def test_a_change_that_fails_halfway_is_taken_back(lysergic):
    before, lysergic.break_rack = copy.deepcopy(lysergic.live), True
    assert "the rack is jammed" in put(("revmix", 50), ("seqbpm", 90))
    assert lysergic.live == before and lysergic.points == {}


def test_only_a_few_restore_points_are_kept(lysergic):
    for i in range(12):
        put(("cutoff", 100 + i))
    assert len(lysergic.points) == relay.KEEP


def test_undo_after_lysergic_was_closed(lysergic):
    put(("cutoff", 100))
    lysergic.points.clear()
    assert "restore point is gone" in synth.call("synth_undo", {})


def test_new_pattern_leaves_the_rest(lysergic):
    v = dict(lysergic.live["v"])
    said = synth.call("synth_new_pattern", {"style": "hard"})
    assert "Hard pattern: C2! . D2~" in said and lysergic.live["v"] == v
    assert "style must be" in synth.call("synth_new_pattern", {"style": "polka"})


def test_play_needs_notes_and_permission(lysergic):
    assert "empty" in synth.call("synth_play", {"on": True}) and lysergic.live["v"]["seqon"] == 0
    synth.call("synth_new_pattern", {})
    lysergic.may_play = False
    assert "MCP tab" in synth.call("synth_play", {"on": True}) and lysergic.live["v"]["seqon"] == 0
    lysergic.may_play = True
    assert "Playing" in synth.call("synth_play", {"on": True}) and lysergic.live["v"]["seqon"] == 1
    assert synth.call("synth_play", {"on": "false"}) == "Stopped." and lysergic.live["v"]["seqon"] == 0
    assert "stop_all_notes" in lysergic.calls


def test_presets_by_plain_name(lysergic):
    assert synth.call("synth_load_preset", {"name": "chrome squelch"}) == "Loaded ACID/Chrome Squelch."
    assert synth.call("synth_load_preset", {"name": "CHROME/Slow Glass"}) == "Loaded PAD/Slow Glass."
    both = synth.call("synth_load_preset", {"name": "Neon 303"})
    assert both.startswith("ERROR") and "ACID/Neon 303" in both and "BASS/Neon 303" in both
    assert synth.call("synth_load_preset", {"name": "BASS/Neon 303"}) == "Loaded BASS/Neon 303."


def test_saving_never_overwrites(lysergic):
    assert synth.call("synth_save", {"name": "Mine", "category": "acid"}) == "Saved as ACID/Mine."
    assert "overwrite" not in lysergic.saved[0]


def test_find_and_status(lysergic):
    found = synth.call("synth_find_control", {"query": "reverb"})
    assert "revmix = 0.00" in found and "revmix2" not in found and "revmix4" not in found
    put(("delaymix", 20))
    assert "Effects in use: delay (delaymix 20.00)" in synth.call("synth_status", {})
    lysergic.live["rack"][1][0]["power"] = False
    assert "delay (off, delaymix 20.00)" in synth.call("synth_status", {})
    assert "seqbpm = 138.00" in synth.call("synth_find_control", {"query": "Tempo"})


def test_closed_off_and_wrong_token_are_plain_words(lysergic, tmp_path, monkeypatch):
    lysergic.settings(token="wrong")
    said = synth.call("synth_status", {})
    assert "refused the connection (401)" in said and "wrong" not in said
    lysergic.settings(port=1)
    assert "Lysergic isn't open" in synth.call("synth_status", {})
    lysergic.settings(enabled=0)
    assert "switched off" in synth.call("synth_status", {})
    monkeypatch.setenv("LOYD_SYNTH_SOCKET", str(tmp_path / "none"))
    assert "relay isn't running" in synth.call("synth_status", {})


def test_the_relay_does_only_its_own_list(lysergic):
    assert relay.answer({"tool": "save_preset", "args": {}}).startswith("ERROR")
    assert relay.answer(["set"]).startswith("ERROR") and relay.answer({"tool": "set", "args": [1]}).startswith("ERROR")
    assert {"synth_" + t for t in relay.TOOLS} == synth.NAMES


def _loyd(code, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("LOYD_")}
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                       env={**e, "LOYD_AUDIT_LOG": "off", **env})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.splitlines()[-1])


LOOK = """
import json, tools, synth
names = {s["function"]["name"] for s in tools.TOOL_SCHEMAS}
print(json.dumps({"on": sorted(synth.NAMES & names), "ask": [n for n in sorted(synth.NAMES) if tools.needs_confirm(n, {})],
  "viewer": [n for n in sorted(synth.NAMES) if tools.execute_tool(n, {}, readonly=True).startswith("DENIED")]}))
"""


def test_off_unless_asked_for_and_guarded_when_on():
    assert _loyd(LOOK)["on"] == []
    got = _loyd(LOOK, LOYD_SYNTH="on", LOYD_SYNTH_SOCKET="/nonexistent")
    assert set(got["on"]) == synth.NAMES and got["ask"] == ["synth_save"]
    assert set(got["viewer"]) == synth.CHANGES | synth.WRITES


HIVE = """
import json, tools, hivenode
seen = {}
class A:
    model, last_outcome = "m", "ok"
    def run(self, q): return seen["execute"]("synth_play", {"on": True})
n = hivenode.Node.__new__(hivenode.Node) if hasattr(hivenode, "Node") else None
cls = next(c for c in vars(hivenode).values() if isinstance(c, type) and hasattr(c, "one_shot"))
n = cls.__new__(cls)
n.agent = lambda **k: (seen.update(k), A())[1]
said = n.one_shot({"prompt": "play"}, 1)["text"]
print(json.dumps({"menu": [s["function"]["name"] for s in seen["tools"]], "said": said}))
"""


def test_hive_jobs_never_play():
    got = _loyd(HIVE, LOYD_SYNTH="on")
    assert not set(got["menu"]) & synth.NAMES and got["said"].startswith("DENIED")
