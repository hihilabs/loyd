"""Profiles — one file that says how Loyd runs on a kind of device (Pocket Loyd 2/n).

    LOYD_PROFILE=pocket loyd            # loads profiles/pocket.json

A profile is a small JSON file of settings. Each one becomes the DEFAULT for an
environment variable Loyd already reads, so a variable set by hand still wins:

    key            env var             meaning
    kits           LOYD_KITS           list of kits to load
    brain_policy   LOYD_BRAIN_POLICY   claude-first | local-first | auto | local-only
    mode           LOYD_MODE           readonly | operator
    ask            LOYD_ASK            when Loyd asks first in the window: elsewhere | never | changes
    model          OLLAMA_AI_MODEL     local model name
    ollama_url     OLLAMA_URL          where the local model is served
    llm_api        LOYD_LLM_API        ollama | openai (llama.cpp, Basalt, vLLM, LM Studio)
    think          LOYD_LLM_THINK      off = ask a thinking model to answer straight away
    num_ctx        LOYD_NUM_CTX        context window asked of Ollama, in tokens (8192 when unset)
    hide_missing   LOYD_HIDE_MISSING   on = leave out tools whose program (docker, dig...) isn't installed
    tools          LOYD_TOOLS          list of CORE tools the model may see (kit tools always stay)
    max_tools      LOYD_MAX_TOOLS      hard cap on the whole menu; Loyd refuses to start above it
    description    (none)              one line for people

Profiles live in profiles/ next to this file, or in LOYD_PROFILES_DIR. Nothing about a
particular deployment (host names, paths, people) belongs in core: put it in a profile
or a kit. Stdlib only; the CLI imports this before anything else reads the environment.
"""
import json
import os
import re

KEYS = {"kits": "LOYD_KITS", "brain_policy": "LOYD_BRAIN_POLICY", "mode": "LOYD_MODE", "ask": "LOYD_ASK",
        "model": "OLLAMA_AI_MODEL", "ollama_url": "OLLAMA_URL",
        "llm_api": "LOYD_LLM_API", "think": "LOYD_LLM_THINK",
        "num_ctx": "LOYD_NUM_CTX", "hide_missing": "LOYD_HIDE_MISSING",
        "tools": "LOYD_TOOLS", "max_tools": "LOYD_MAX_TOOLS"}
LISTS = ("kits", "tools")
NUMBERS = ("max_tools", "num_ctx")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


class ProfileError(Exception):
    pass


def profiles_dir(env=None):
    env = os.environ if env is None else env
    return env.get("LOYD_PROFILES_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")


def load(name, directory=None):
    """Read and validate profiles/<name>.json -> {env var: value string}."""
    if not _NAME.match(name or ""):
        raise ProfileError(f"profile name {name!r} must match {_NAME.pattern}")
    path = os.path.join(directory or profiles_dir(), f"{name}.json")
    try:
        with open(path) as f:
            data = json.load(f)
    except OSError:
        raise ProfileError(f"profile '{name}' not found at {path}")
    except ValueError as e:
        raise ProfileError(f"{path}: not valid JSON ({e})")
    if not isinstance(data, dict):
        raise ProfileError(f"{path}: a profile is a JSON object")
    out = {}
    for key, val in data.items():
        if key == "description":
            continue
        if key not in KEYS:
            raise ProfileError(f"{path}: unknown key '{key}' (known: {', '.join(sorted(KEYS))}, description)")
        if key in LISTS:
            if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
                raise ProfileError(f"{path}: '{key}' must be a list of names")
            val = ",".join(x.strip() for x in val)
        elif key in NUMBERS:
            if not isinstance(val, int) or isinstance(val, bool) or val < 1:
                raise ProfileError(f"{path}: '{key}' must be a whole number above 0")
            val = str(val)
        elif not isinstance(val, str) or not val.strip():
            raise ProfileError(f"{path}: '{key}' must be text")
        out[KEYS[key]] = val.strip()
    return out


def apply(env=None):
    """Load LOYD_PROFILE (if set) and fill in every variable the environment doesn't
    already set. Returns the profile name, or '' when none is selected. A bad or
    missing profile stops Loyd with a one-line reason rather than running half-configured."""
    env = os.environ if env is None else env
    name = env.get("LOYD_PROFILE", "").strip()
    if not name:
        return ""
    try:
        settings = load(name, profiles_dir(env))
    except ProfileError as e:
        raise SystemExit(f"LOYD_PROFILE: {e}")
    for var, val in settings.items():
        env.setdefault(var, val)
    return name


def trim_menu(schemas, kit_tools, env=None):
    """Apply LOYD_TOOLS / LOYD_MAX_TOOLS to a tool menu. Returns (kept schemas, hidden names).

    LOYD_TOOLS lists the core tools to keep; kit tools (names in `kit_tools`) always stay,
    since choosing kits is how a profile chooses them. Unset = keep everything. A name in
    LOYD_TOOLS that isn't a core tool, or a menu larger than LOYD_MAX_TOOLS, is an error:
    a typo or an over-full menu should stop the start, not silently change what Loyd can do."""
    env = os.environ if env is None else env
    names = [s["function"]["name"] for s in schemas]
    raw = env.get("LOYD_TOOLS", "").strip()
    kept = list(schemas)
    if raw:
        allow = {t.strip() for t in raw.split(",") if t.strip()}
        core = {n for n in names if n not in kit_tools}
        unknown = sorted(allow - core)
        if unknown:
            raise ProfileError(f"LOYD_TOOLS names unknown core tool(s): {', '.join(unknown)}")
        kept = [s for s in schemas if s["function"]["name"] in allow or s["function"]["name"] in kit_tools]
    cap = env.get("LOYD_MAX_TOOLS", "").strip()
    if cap:
        if not cap.isdigit() or int(cap) < 1:
            raise ProfileError(f"LOYD_MAX_TOOLS must be a whole number above 0, got {cap!r}")
        if len(kept) > int(cap):
            raise ProfileError(f"the tool menu has {len(kept)} tools but LOYD_MAX_TOOLS is {cap}: "
                               "load fewer kits or list fewer tools")
    kept_names = {s["function"]["name"] for s in kept}
    return kept, [n for n in names if n not in kept_names]
