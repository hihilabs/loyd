"""No-model mode — Loyd's tools and notes with no model at all (Pocket Loyd 3/n).

When no model can run (no cloud, no GPU, a flat battery budget) the tools are still
worth having. This turns the tool menu into something a person drives directly:

    loyd --no-model               # a prompt: a number or tool name runs it, any other text searches the notes
    loyd --no-model ops_memory    # one shot
    /menu, /run <tool> [k=v ...]  # the same from inside a normal session

Nothing here talks to a model. Every run goes through the same executor as a model's
call would (so: the same read-only rules, the same y/N on writes, the same audit log),
and only tools on the current menu can be picked. Stdlib only.
"""


class Cancelled(Exception):
    pass


def _fn(schema):
    return schema["function"]


def menu_text(schemas, write_tools=()):
    """The numbered menu, one line per tool."""
    lines = []
    for i, s in enumerate(schemas, 1):
        f = _fn(s)
        desc = (f.get("description") or "").split(". ")[0].rstrip(".")
        tag = " (asks y/N)" if f["name"] in write_tools else ""
        lines.append(f"{i:>3}  {f['name']}{tag} — {desc}")
    return "\n".join(lines)


def find_tool(schemas, key):
    """A menu entry by number, exact name, or a fragment that matches exactly one name.
    Returns (schema, None) or (None, why)."""
    key = (key or "").strip()
    if not key:
        return None, "no tool named"
    if key.isdigit():
        n = int(key)
        return (schemas[n - 1], None) if 1 <= n <= len(schemas) else (None, f"no tool number {n} (1–{len(schemas)})")
    names = [_fn(s)["name"] for s in schemas]
    if key in names:
        return schemas[names.index(key)], None
    hits = [i for i, n in enumerate(names) if key.lower() in n.lower()]
    if len(hits) == 1:
        return schemas[hits[0]], None
    if not hits:
        return None, f"no tool matches '{key}'"
    return None, f"'{key}' matches {len(hits)} tools: {', '.join(names[i] for i in hits[:6])}"


def _convert(spec, text):
    """Typed value for one parameter, or raise ValueError with a reason a person can act on."""
    if spec.get("type") == "integer":
        try:
            v = int(text)
        except ValueError:
            raise ValueError("needs a whole number")
        lo, hi = spec.get("minimum"), spec.get("maximum")
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f"must be between {lo} and {hi}")
        return v
    if spec.get("enum") and text not in spec["enum"]:
        raise ValueError(f"must be one of: {', '.join(spec['enum'])}")
    return text


def collect_args(schema, ask, given=None, tries=3):
    """Fill a tool's parameters: `given` first (k=v from the command line), then ask for
    what is missing. With nothing given, every parameter is asked (Enter skips an optional
    one); with some given, only missing REQUIRED ones are asked, so `ping host=x` just
    runs. `ask(prompt) -> str`. Raises Cancelled when a required one is left empty or a
    value stays invalid."""
    params = _fn(schema).get("parameters") or {}
    props, required = params.get("properties") or {}, set(params.get("required") or [])
    given = dict(given or {})
    unknown = sorted(set(given) - set(props))
    if unknown:
        raise Cancelled(f"{_fn(schema)['name']} has no parameter: {', '.join(unknown)}")
    args = {}
    for name in sorted(props, key=lambda p: (p not in required, list(props).index(p))):
        spec = props[name]
        hint = spec.get("description") or ""
        if spec.get("enum"):
            hint = (hint + " " if hint else "") + "[" + "|".join(spec["enum"]) + "]"
        label = f"  {name}{'' if name in required else ' (optional, Enter to skip)'}{' — ' + hint if hint else ''}: "
        text = given.get(name)
        if text is None and given and name not in required:
            continue                                 # values were typed: don't quiz about the optional rest
        for attempt in range(tries):
            if text is None:
                text = ask(label)
            text = str(text).strip()
            if not text:
                if name in required:
                    raise Cancelled(f"{name} is required")
                break
            try:
                args[name] = _convert(spec, text)
                break
            except ValueError as e:
                if name in given or attempt == tries - 1:
                    raise Cancelled(f"{name}: {e}")
                print(f"  {name} {e}")
                text = None
    return args


def parse_kv(words):
    """['host=example.com', 'count=3'] -> {'host': 'example.com', 'count': '3'}; a word
    without '=' is an error (it is probably a value with a space in it: quote it)."""
    out = {}
    for w in words:
        if "=" not in w:
            raise Cancelled(f"'{w}' is not name=value")
        k, v = w.split("=", 1)
        out[k.strip()] = v
    return out


def run_tool(schemas, key, ask, execute, should_confirm=None, confirm=None, given=None):
    """Pick a tool, fill its parameters, pass the gate, run it. Returns the text to show."""
    schema, why = find_tool(schemas, key)
    if schema is None:
        return f"{why}. /menu lists the tools."
    name = _fn(schema)["name"]
    try:
        args = collect_args(schema, ask, given)
    except Cancelled as e:
        return f"cancelled: {e}"
    if should_confirm and should_confirm(name, args) and not (confirm and confirm(name, args)):
        return "declined — nothing was run"
    return execute(name, args)


def handle(line, schemas, ask, execute, should_confirm=None, confirm=None):
    """One line typed at the no-model prompt: a tool (number, name or fragment, with
    optional name=value words) runs; anything else searches the notes when search_kb
    is on the menu."""
    words = line.split()
    if not words:
        return ""
    schema, _ = find_tool(schemas, words[0])
    looks_like_args = all("=" in w for w in words[1:])
    if schema is not None and looks_like_args:
        try:
            given = parse_kv(words[1:])
        except Cancelled as e:
            return f"cancelled: {e}"
        return run_tool(schemas, words[0], ask, execute, should_confirm, confirm, given)
    if any(_fn(s)["name"] == "search_kb" for s in schemas):
        return execute("search_kb", {"query": line})
    return f"no tool matches '{words[0]}', and notes search (search_kb) is not on this menu. /menu lists the tools."
