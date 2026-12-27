#!/usr/bin/python3
"""A stand-in media player on the session bus (MPRIS), for testing hihi-app's control bar.
  fake_player.py <name> <Playing|Paused|Stopped> <title> <track id or -> [identity]
Stopped means an idle browser tab: nothing it can play.
Every button press is printed as a line."""
import sys

from gi.repository import Gio, GLib

name, status, title, track = sys.argv[1:5]
identity = sys.argv[5] if len(sys.argv) > 5 else name.capitalize()
XML = """<node><interface name="org.mpris.MediaPlayer2"><property name="Identity" type="s" access="read"/></interface>
<interface name="org.mpris.MediaPlayer2.Player">
<method name="PlayPause"/><method name="Next"/><method name="Previous"/>
<method name="Seek"><arg type="x" direction="in"/></method>
<method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
<property name="PlaybackStatus" type="s" access="read"/><property name="Metadata" type="a{sv}" access="read"/>
<property name="Position" type="x" access="read"/><property name="CanSeek" type="b" access="read"/>
<property name="CanPlay" type="b" access="read"/>
<property name="CanGoNext" type="b" access="read"/><property name="CanGoPrevious" type="b" access="read"/>
</interface></node>"""
now = {"status": status, "pos": 65_000_000}


def prop(_c, _s, _p, _i, key):
    if key == "Identity":
        return GLib.Variant("s", identity)
    meta = {"xesam:title": GLib.Variant("s", title), "xesam:artist": GLib.Variant("as", ["Some Artist"]),
            "mpris:length": GLib.Variant("x", 245_000_000)}
    if track != "-":
        meta["mpris:trackid"] = GLib.Variant("o", track)
    return {"PlaybackStatus": GLib.Variant("s", now["status"]), "Metadata": GLib.Variant("a{sv}", meta),
            "Position": GLib.Variant("x", now["pos"]), "CanSeek": GLib.Variant("b", True),
            "CanPlay": GLib.Variant("b", status != "Stopped"),
            "CanGoNext": GLib.Variant("b", True), "CanGoPrevious": GLib.Variant("b", False)}[key]


def call(_c, _s, _p, _i, method, args, invocation):
    print(method, *args.unpack(), flush=True)
    if method == "PlayPause":
        now["status"] = "Paused" if now["status"] == "Playing" else "Playing"
    if method == "SetPosition":
        now["pos"] = args.unpack()[1]
    invocation.return_value(None)


def got_bus(bus, _n):
    for iface in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
        bus.register_object("/org/mpris/MediaPlayer2", iface, call, prop, None)


Gio.bus_own_name(Gio.BusType.SESSION, f"org.mpris.MediaPlayer2.{name}", 0, got_bus,
                 lambda *_: print("ready", flush=True), None)
GLib.MainLoop().run()
