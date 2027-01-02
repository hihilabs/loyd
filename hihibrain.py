"""
hihilabs brain tools for Loyd — all roads go through hihi (2026-11-20).

The claude.ai connector gave a session a shell on Tokyo7 and no way to read or
write hihilabs: no project brief, no "save this decision", no handoff. A plan
written in a claude.ai session on 2026-11-18 sat outside hihi for two days.

This passes hihilabs' own brain tools through, unchanged: project_brief,
create_project_memory, create_project_note, create_task, list_projects, get_project,
task_brief, log_handoff, list_open_gaps, search_history, calendar_agenda, project_admin. Nothing is redefined
here. The tool list and schemas are read from hihilabs at start-up, and every
call is handed to the same door the VS Code sessions use (hihilabs
scripts/brain_door.sh, verb `mcp`), which keeps its own allowlist, its own audit
log and its "never arm a paid API" rule.

  LOYD_BRAIN_CMD   the command that runs that door, speaking MCP over stdio.
                   Unset = no brain tools (the default; the CLI stays as it was).
                   On the VPS, beside hihilabs:
                     /usr/sbin/runuser -u hihilabs.xyz -- /bin/bash /var/www/vhosts/hihilabs.xyz/app/scripts/brain_door.sh
                   From another machine, through the brain key:
                     ssh -F /dev/null -i ~/.ssh/hihilabs_brain -o IdentitiesOnly=yes -o BatchMode=yes root@<vps public ip> mcp
  LOYD_BRAIN_TIMEOUT   seconds per call (default 60)

One short-lived process per call: start, initialize, call, read the answer, then end.
Slower than a held connection by a Django boot, and it cannot leak or wedge.
These are notes, not ops: read-only tokens get them too (leaving a note is the
point), and they act on hihilabs, never on LOYD_REMOTE. Stdlib only.
"""
import json
import os
import shlex
import subprocess
import threading

# create_task (2026-12-11, hihilabs task #905): Andrew said "task it" in a phone chat
# and the chat could only leave a memory asking someone else to file it. A task is
# note-class like a memory: it records work, it runs nothing, so read-only tokens
# get it too. Changing other tasks (update_task) stays off the door.
# calendar_agenda (2026-12-17, hihilabs task #921): Andrew keeps his calendar in hihi
# and wants it as the one stop, so a chat on the connector can see his day: events,
# habit blocks, reminders and dated tasks. Read-only, so read-only tokens get it too.
# Calendar writes (set_reminder and the like) stay off the door until a later step.
# project_admin (2026-12-20, hihilabs task #916, gap 438): Andrew said yes twice to
# archiving Nationole and folding Lost Signal under FCKRY, and no agent could. It
# changes a project's status, client or parent only, names who decided it, and hands
# back any open work for a person to choose on. Unlike the notes above it changes
# real records, so read-only tokens do not get it (see _guarded).
# loyd_status (2026-12-28): what Loyd is doing by himself in Hi Hi, for the window's
# "Loyd at work" view. Read-only.
# give_to_loyd (2026-12-28): the window's "Give to Loyd" button. Hands one task to Loyd or
# takes it back, nothing else, so update_task still stays off the door. It sets him to work,
# so read-only tokens do not get it.
# move_task (2027-01-01): binsky on the Pixel, "No way to complete / alt task on tap". The
# window's task buttons move one task's status, nothing else, through update_task's own rules
# in hihilabs. update_task still stays off the door. It changes real records, so operator only.
ALLOWED = ("project_brief", "create_project_memory", "create_project_note", "create_task", "list_projects",
           "get_project", "task_brief", "log_handoff", "list_open_gaps", "search_history", "calendar_agenda",
           "project_admin", "loyd_status", "give_to_loyd", "move_task")
OPERATOR_ONLY = ("project_admin", "give_to_loyd", "move_task")
# hihi_rules.md (2026-12-27): Andrew wants every LLM that works with hihi to start the
# same way, not only the Claude accounts where he pasted the rules by hand. MCP servers
# hand clients an `instructions` text on connect; this file is that text. Clients may use
# only the start of it (Codex: the first 512 characters), so the brain loop comes first.
RULES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hihi_rules.md")
# What changes the shared memory. Loyd's local model asks a person before any of these,
# and leaves them alone when nobody is there to ask (2026-12-27): a small model writing
# unwatched into the memory every agent reads is how a wrong "fact" spreads.
WRITES = ("create_project_memory", "create_project_note", "create_task", "log_handoff", "project_admin",
          "give_to_loyd", "move_task")
_PROTOCOL = "2024-11-05"


def command():
    raw = os.getenv("LOYD_BRAIN_CMD", "").strip()
    return shlex.split(raw) if raw else []


def _timeout():
    try:
        return max(5, int(os.getenv("LOYD_BRAIN_TIMEOUT", "60")))
    except ValueError:
        return 60


def _rpc(requests, want_id, cmd=None):
    """Run the door once: send the handshake and `requests`, return the result of `want_id`.
    Raises RuntimeError with a plain reason on any failure."""
    cmd = cmd or command()
    if not cmd:
        raise RuntimeError("hihilabs brain tools are not configured (LOYD_BRAIN_CMD is unset)")
    lines = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
              "params": {"protocolVersion": _PROTOCOL, "capabilities": {},
                         "clientInfo": {"name": "loyd-hihibrain", "version": "1"}}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"}] + list(requests)
    env = dict(os.environ, SSH_ORIGINAL_COMMAND="mcp")      # the door's verb when run locally
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, env=env)
    except OSError as e:
        raise RuntimeError(f"could not start the hihilabs door: {e}")
    # stdin stays open until the answer is read: hihilabs' server drops a call that is
    # still running when its input ends. A reader thread makes the wait interruptible.
    found, err_tail = {}, []

    def read_out():
        for line in p.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") == want_id:
                found["msg"] = msg
                return

    def read_err():
        for line in p.stderr:
            if line.strip():
                err_tail[:] = [line.strip()]

    t_out = threading.Thread(target=read_out, daemon=True)
    t_err = threading.Thread(target=read_err, daemon=True)
    t_out.start(); t_err.start()
    try:
        try:
            p.stdin.write("".join(json.dumps(m) + "\n" for m in lines))
            p.stdin.flush()
        except (BrokenPipeError, OSError):
            pass                                            # it died early; the reader reports why
        t_out.join(_timeout())
        timed_out = t_out.is_alive()
    finally:
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(3)
    msg = found.get("msg")
    if msg is None:
        if timed_out:
            raise RuntimeError(f"hihilabs did not answer within {_timeout()} s")
        tail = err_tail[0] if err_tail else "no output"
        raise RuntimeError(f"hihilabs gave no answer (exit {p.returncode}): {tail[:300]}")
    if "error" in msg:
        raise RuntimeError(str((msg["error"] or {}).get("message") or msg["error"])[:400])
    return msg.get("result") or {}


def rules():
    """The standing rules for any LLM on the connector; None when this box is not in the
    hive, or the file is missing: Loyd starts without them."""
    if not command():
        return None
    try:
        with open(RULES_FILE, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def discover(cmd=None):
    """[OpenAI-style tool schema] for the brain tools hihilabs offers, limited to ALLOWED.
    [] when the door is not configured or does not answer: Loyd starts without them."""
    if not (cmd or command()):
        return []
    try:
        tools = _rpc([{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}], 1, cmd).get("tools") or []
    except RuntimeError:
        return []
    out = []
    for t in tools:
        name = t.get("name")
        if name in ALLOWED:
            out.append({"type": "function", "function": {
                "name": name,
                "description": "[hihilabs] " + str(t.get("description") or "")[:900],
                "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}})
    return out


def call(name, args, cmd=None):
    if name not in ALLOWED:
        return f"ERROR: '{name}' is not a hihilabs brain tool."
    try:
        res = _rpc([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": name, "arguments": args or {}}}], 1, cmd)
    except RuntimeError as e:
        return f"ERROR: {e}"
    text = "\n".join(c.get("text", "") for c in (res.get("content") or []) if c.get("type") == "text")
    if res.get("isError"):
        return f"ERROR: {text[:2000] or 'hihilabs refused the call'}"
    return text or "(empty answer)"


def chats(what, data, cmd=None):
    """The window's own line to Hi Hi's chat threads (gui.py): load, save or fresh.
    NOT a tool: it writes what a person said, so it is never offered to a model.
    Raises RuntimeError when Hi Hi is away or too old, PermissionError when it says no."""
    cmd = list(cmd or command())
    if not cmd:
        raise RuntimeError("this box is not joined to Hi Hi")
    if cmd[-1] == "mcp":                                    # over ssh the verb is the last word
        cmd[-1:] = ["chat", what]
    try:
        p = subprocess.run(cmd, input=json.dumps(data) + "\n", capture_output=True, text=True, timeout=_timeout(),
                           env=dict(os.environ, SSH_ORIGINAL_COMMAND=f"chat {what}"))
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Hi Hi did not answer within {_timeout()} s")
    except OSError as e:
        raise RuntimeError(f"could not reach Hi Hi: {e}")
    try:
        out = json.loads(next(x for x in reversed(p.stdout.splitlines()) if x.startswith("{")))
    except (StopIteration, ValueError):
        out = {}
    if p.returncode or not out:
        raise RuntimeError(str(out.get("error") or (p.stderr.strip().splitlines() or ["no answer"])[-1])[:300])
    if "error" in out:
        raise PermissionError(str(out["error"])[:300])
    return out


# for_small_model (2026-12-29): on Binsky-Box "list my projects" failed. list_projects answers with
# every hihilabs project, archived ones too, with rates and hours: about 35 KB, more than the
# local model's 16K-token window, so the model call errored. Loyd's local model gets this short
# view instead; MCP clients (Claude and the like) still get the full answer.
_OPEN = ("active", "paused", "", None)


def for_small_model(name, args, text):
    """A shorter answer for Loyd's local model, or `text` unchanged."""
    if name != "list_projects" or not isinstance(text, str) or text.startswith(("ERROR", "DENIED")):
        return text
    try:
        rows = json.loads(text).get("projects")
    except (ValueError, AttributeError):
        return text
    if not isinstance(rows, list):
        return text
    asked = (args or {}).get("status")
    keep = [p for p in rows if isinstance(p, dict) and (asked or p.get("status") in _OPEN)]
    head = f"{len(keep)} projects" + ("" if asked or len(keep) == len(rows) else
                                      f" (active and paused; {len(rows) - len(keep)} done or archived left out: "
                                      "ask with status='done' or 'archived' for those)")
    out = [head + ". id | name | client | open tasks: todo, doing, blocked | inside project"]
    for p in keep:
        out.append(" | ".join([str(p.get("id")), str(p.get("name") or ""), str(p.get("client") or "-"),
                               f"{p.get('tasks_todo', 0)}, {p.get('tasks_doing', 0)}, {p.get('tasks_blocked', 0)}",
                               str(p.get("parent_id") or "-")]) + (f" | {p['status']}" if p.get("status") not in ("active", None) else ""))
    return "\n".join(out)


def _guarded(name, args, readonly):
    """Read-only tokens may leave notes, never a hard stop: a memory titled 'STOP: …' is
    read by every agent as an order to halt, which is an operator's call (red team 2026-11-20)."""
    if readonly and name in OPERATOR_ONLY:
        what = {"give_to_loyd": "sets Loyd to work", "move_task": "changes a task"}.get(name, "changes a project's status, client or place")
        return f"DENIED: {name} {what}, so it needs an operator token."
    if readonly and name == "create_project_memory" and str((args or {}).get("title") or "").strip().upper().startswith("STOP"):
        return "DENIED: a hard stop ('STOP: …' memory) needs an operator token. Save it as an ordinary memory, or ask an operator."
    return call(name, args)


def install(tool_schemas, impl):
    """Add the brain tools to Loyd's tool table. Returns the names installed."""
    names = []
    for schema in discover():
        name = schema["function"]["name"]
        if name in impl:                                   # never shadow one of Loyd's own tools
            continue
        tool_schemas.append(schema)
        impl[name] = (lambda n: lambda args, readonly=False: _guarded(n, args, readonly))(name)
        names.append(name)
    return names
