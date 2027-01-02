"""
Keep Loyd's own secrets away from read-only callers (2026-12-30).

A read-only MCP token, a read-only grant, a viewer in the window or a job from the hive
could run `printenv` or `cat /proc/1/environ` and read LOYD_MCP_TOKENS, operator tokens
included. Three layers stop that; only the first is a real boundary:

1. tools._exec runs a read-only caller's local commands as an unprivileged user
   (LOYD_READONLY_USER, default 65534 "nobody") through setpriv. That user can't read the
   server's /proc/<pid>/environ or its private files. It needs Loyd to run as root with
   CAP_SETUID and CAP_SETGID; without them Loyd says so at start and keeps to 2 and 3.
2. Their commands get an environment with every secret-named variable taken out.
3. Anything a read-only call returns has this box's own secret values replaced, and
   commands or paths naming the places secrets live are refused.

Commands run on another machine (LOYD_REMOTE) aren't covered by 1: use an unprivileged
login there (LOYD_REMOTE_READONLY, MCP.md).
"""
import os
import re

MARK = "[hidden: Loyd's secret]"
_NAME = re.compile(r"TOKEN|KEY|SECRET|PASSW|CREDENTIAL|COOKIE|LOYD_BRAIN_CMD", re.I)
# Where secrets live on a Loyd box. Best effort: a glob can get round a pattern, which is why 1 exists.
PLACES = re.compile(r"""(?xi)
    /proc/[^\s/]+/(environ|mem|maps|fd|cwd|root)\b | \benviron\b
  | (^|[\s/'"=])\.env(?!\.example)(\.[\w-]+)?($|[\s'";|&)]) | \.ssh(/|\b) | \bauthorized_keys\b | \bid_(rsa|ed25519|ecdsa)\w*
  | gui-places\.json | gui-tailscale\.json | audit\.jsonl | /etc/loyd(/|\b)
""")


def is_secret_name(name):
    return bool(_NAME.search(name or ""))


def values(env=None):
    """This box's own secret values, longest first (so a token inside a longer line goes whole)."""
    env = os.environ if env is None else env
    found = set()
    for name, value in env.items():
        if not is_secret_name(name):
            continue
        parts = [value]
        if name.endswith("_TOKENS"):                   # user:role:token, comma separated
            parts += [entry.split(":")[-1] for entry in value.split(",")]
        for p in parts:
            p = p.strip()
            if len(p) >= 8 and not os.path.exists(p):  # a key file's path is not the secret
                found.add(p)
    return sorted(found, key=len, reverse=True)


def clean_env(env=None):
    """The environment for a read-only caller's command: no secret-named variables."""
    env = os.environ if env is None else env
    return {k: v for k, v in env.items() if not is_secret_name(k)}


def redact(text, secrets=None):
    if not text:
        return text
    for s in (values() if secrets is None else secrets):
        if s in text:
            text = text.replace(s, MARK)
    return text


def names_a_secret_place(text):
    return bool(PLACES.search(text or ""))
