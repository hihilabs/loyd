#!/usr/bin/python3
"""Run inside dbus-run-session: drive hihi-app's Media against stand-in players, print JSON."""
import json
import os
import subprocess
import sys
from importlib.machinery import SourceFileLoader

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
app = SourceFileLoader("hihiapp", os.path.join(HERE, "..", "..", "deploy", "desktop", "hihi-app")).load_module()
GLib, Gio = app.GLib, app.Gio


def player(*args):
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_player.py"), *args], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "ready"
    return p


def settle(ms=500):
    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()


seen, out = [], {}
media = app.Media(Gio.bus_get_sync(Gio.BusType.SESSION, None), seen.append)


def look():
    media.poll()
    settle()
    return seen[-1]


out["nothing"] = look()
idle = player("brave.instance2", "Stopped", "", "-", "Brave")
out["idle_tab"] = look()
paused = player("aaa", "Paused", "Old song", "/t/1")
out["paused"] = look()
playing = player("chromium.instance7", "Playing", "New song", "-", "iChunez")
out["playing"] = look()
media.press("Next")
media.seek(100)                     # no track id: moves by the difference
media.press("PlayPause")
settle()
out["after_pause"] = look()         # stays on the one that was shown
playing.terminate()
playing.wait()
out["gone"] = look()
media.seek(30)
media.press("Previous")
settle()
paused.terminate()
idle.terminate()
out["presses"] = {"ichunez": playing.stdout.read().split("\n")[:-1], "aaa": paused.stdout.read().split("\n")[:-1]}
out["clock"] = [app.clock(5), app.clock(65), app.clock(3725)]
print(json.dumps(out))
