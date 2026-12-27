"""Lysergic, the software synth on this computer, as tools for Loyd (2026-12-27).

  LOYD_SYNTH          "on" = offer the synth_ tools. Unset = none, so nothing changes elsewhere.
  LOYD_SYNTH_SOCKET   the relay's socket (default /run/hihi-synth/synth.sock)

The work is done by deploy/desktop/hihi-synth, which runs on the computer beside Lysergic and
holds its token; this file only knows the tool list and passes calls to that socket. Looking
is open to every caller, changing the sound needs an operator, and saving a file asks a
person first (WRITES). Jobs from the hive get none of these: nobody asked for music there.
Stdlib only.
"""
import json
import os
import socket

SOCKET = "/run/hihi-synth/synth.sock"
WRITES = {"synth_save"}                                 # a file on disk: a person says yes
CHANGES = {"synth_set", "synth_load_preset", "synth_new_pattern", "synth_play", "synth_undo"}


def _tool(name, description, required=(), /, **props):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props, "required": list(required)}}}


TOOL_SCHEMAS = [
    _tool("synth_status", "The Lysergic synthesizer on this computer: what is loaded, its main settings, effects in use."),
    _tool("synth_set",
          "Change the synth's sound or tempo. Change ONLY what the person asked for. Controls: cutoff (Hz, lower is "
          "darker), resonance, envmod, accent (0-100), decay (ms), volume (dB), seqbpm (tempo), seqswing (0-75), "
          "fxdrive (distortion, 0-100), delaymix, delayfb, revmix, revsize, chorusmix (0-100). For any other control "
          "use synth_find_control first. A number they name goes in 'value'. For more, less, add, bigger, a bit: use "
          "'by' instead, which moves it from where it is now (10 is a bit, 30 is a lot; on cutoff, 100 and 500).",
          ["changes"],
          changes={"type": "array", "items": {"type": "object", "required": ["param"], "properties": {
              "param": {"type": "string"}, "value": {"type": ["string", "number"]}, "by": {"type": "number"}}}}),
    _tool("synth_find_control", "Find a synth control by one word (reverb, attack, swing). Gives its id, value and range.",
          ["query"], query={"type": "string"}),
    _tool("synth_find_preset", "Find synth presets by one word (acid, bass, pad, lead).", ["query"], query={"type": "string"}),
    _tool("synth_load_preset", "Load a synth preset by name. It replaces the sound that is loaded.", ["name"],
          name={"type": "string"}),
    _tool("synth_new_pattern", "Write a new 16-step pattern for the synth's sequencer. It changes the notes only, and "
          "one call finishes the request.",
          style={"type": "string", "enum": ["Classic", "Hard", "Melodic", "Sparse"]}),
    _tool("synth_play", "Start (on: true) or stop (on: false) the synth's pattern, out loud on the speakers.", ["on"],
          on={"type": "boolean"}),
    _tool("synth_check_sound", "Measure the synth's sound silently: loudness, brightness, stereo width, clipping."),
    _tool("synth_undo", "Take back Loyd's last change to the synth."),
    _tool("synth_save", "Save the synth's sound as a preset. Only when the person asks to save.", ["name"],
          name={"type": "string"}, category={"type": "string", "description": "such as BASS, ACID, PAD"}),
]
NAMES = {s["function"]["name"] for s in TOOL_SCHEMAS}


def enabled():
    return os.getenv("LOYD_SYNTH", "").strip().lower() in ("on", "1", "true", "yes")


def call(name, args, timeout=90):
    if name not in NAMES:
        return f"ERROR: '{name}' is not a synth tool."
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    try:
        with s:
            s.connect(os.getenv("LOYD_SYNTH_SOCKET") or SOCKET)
            s.sendall(json.dumps({"tool": name[len("synth_"):], "args": args or {}}).encode() + b"\n")
            with s.makefile("rb") as f:
                return str(json.loads(f.readline(200_000))["text"])
    except TimeoutError:
        return "ERROR: the synth took too long to answer. The change may or may not have happened: check with synth_status."
    except (FileNotFoundError, ConnectionRefusedError):
        return "ERROR: the synth relay isn't running on this computer. Opening the Hi Hi window starts it."
    except (OSError, ValueError, KeyError, TypeError) as e:
        return f"ERROR: the synth relay didn't answer ({type(e).__name__})."


def install(tool_schemas, impl, write_tools, operator_tools):
    """Add the synth tools to Loyd's tool table when LOYD_SYNTH is on. Returns the names."""
    if not enabled():
        return []
    for schema in TOOL_SCHEMAS:
        name = schema["function"]["name"]
        tool_schemas.append(schema)
        impl[name] = (lambda n: lambda args, readonly=False: call(n, args))(name)
    write_tools |= WRITES                               # in place: importers hold these sets
    operator_tools |= CHANGES
    return sorted(NAMES)
