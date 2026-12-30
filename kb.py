"""
Loyd knowledge base — notes and runbooks on disk that Loyd can search, so it
still knows how this stack works when the internet (and Claude) is gone.

RETRIEVAL ONLY. Notes are handed to the model as context at question time;
they are never training data. Each note may carry a first line
`<!-- source: human | claude -->` so a future training export can skip
Claude-written text (Anthropic terms).

Searched: every *.md under the kb dirs, plus the repo's own docs.
Shelves: a note's folder is its shelf ('kb', 'kb/runbooks'; the repo docs are 'docs'). A
folder's `_shelf.txt` holds a one-line label of what is on it. Results carry the whole path
(note › heading › sub-heading), and `shelf=` keeps a search to one shelf.
  LOYD_KB_DIRS   extra directories, colon-separated (default: ./kb next to this file)
  LOYD_KB_BUILTIN  "off" = leave out the shipped ./kb (it describes the Hi Hi stack)
Stdlib-only ranked keyword search (BM25 over heading sections).
"""
import math
import os
import re
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
REPO_DOCS = ["README.md", "MAP.md", "MCP.md", "FINDINGS.md", "BACKLOG.md", "audits/README.md"]
_WORD = re.compile(r"[a-z0-9][a-z0-9_.-]*[a-z0-9]|[a-z0-9]")
# Pointer pages: one line about everything, so they match every query a little. Their score is
# halved so the page that holds the answer comes first (kb/search_eval.jsonl, 2026-12-29:
# MAP.md had grown into the top hit for questions MCP.md answers).
HUB_DOCS = {"MAP.md": 0.5}
_STOP = set("the a an and or of to in on for is are be it this that with as at by from "
            "how what when where why do does i you we our your".split())


def kb_dirs():
    extra = [d for d in os.getenv("LOYD_KB_DIRS", "").split(":") if d.strip()]
    # LOYD_KB_BUILTIN=off leaves out the shipped kb/ (notes about the Hi Hi stack on
    # Tokyo7), for a Loyd on someone else's box; his own docs stay searchable.
    if os.getenv("LOYD_KB_BUILTIN", "").strip().lower() == "off":
        return extra
    return [os.path.join(_HERE, "kb")] + extra


def _files():
    out = {}
    for d in kb_dirs():
        if os.path.isdir(d):
            for root, _, names in os.walk(d):
                for n in sorted(names):
                    if n.endswith(".md"):
                        p = os.path.join(root, n)
                        out[os.path.relpath(p, os.path.dirname(d))] = p
    for rel in REPO_DOCS:
        p = os.path.join(_HERE, rel)
        if os.path.isfile(p):
            out[rel] = p
    return out


def _tokens(text):
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


# ── shelves: the folder a note sits in, with a one-line label of what is on it ──
DOCS_SHELF = "docs"
DOCS_LABEL = "Loyd's own docs: README, MCP server and security, findings, backlog, audit scopes"
SHELF_FILE = "_shelf.txt"       # first line = the label; not a note, never searched


def shelf_of(name):
    """The shelf a note name is on: its folder ('kb', 'kb/runbooks'), or 'docs' for the repo's own docs."""
    if name in REPO_DOCS:
        return DOCS_SHELF
    return os.path.dirname(name) or DOCS_SHELF


def _on_shelf(name, shelf):
    """A shelf holds its sub-shelves too: shelf 'kb' covers 'kb/runbooks'."""
    s = shelf_of(name)
    return s == shelf or s.startswith(shelf + "/")


def _clean_shelf(shelf):
    return (shelf or "").strip().strip("/").lower()


def shelves(files=None):
    """-> {shelf: (label, number of notes)}, label '' when the folder has no _shelf.txt."""
    files = _files() if files is None else files
    out = {}
    for name, path in files.items():
        s = shelf_of(name)
        if s not in out:
            label = DOCS_LABEL if s == DOCS_SHELF else ""
            if s != DOCS_SHELF:
                try:
                    with open(os.path.join(os.path.dirname(path), SHELF_FILE), errors="replace") as f:
                        label = f.readline().strip()[:160]
                except OSError:
                    pass
            out[s] = [label, 0]
        out[s][1] += 1
    return {s: (v[0], v[1]) for s, v in sorted(out.items())}


def shelf_map(files=None):
    """One line per shelf, for the no-match message and the tool description."""
    return "\n".join(f"- {s} ({n} note{'s' if n != 1 else ''}){': ' + label if label else ''}"
                     for s, (label, n) in shelves(files).items())


_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE = re.compile(r"^\s*(```+[^`]*$|~~~)")      # "```bash …``` one-liner" in prose is not a fence
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _sections(path):
    """-> [(trail, heading, body)]: one entry per heading with text under it. `trail` is the
    headings above it, outermost first (the breadcrumb). A '#' line inside a code fence is a
    shell comment, not a heading."""
    stack, buf, out, fenced = [], [], [], False      # stack: [(level, title)]

    def flush():
        body = "".join(buf)
        if _COMMENT.sub("", body).strip():
            out.append(([t for _, t in stack[:-1]], stack[-1][1] if stack else "", body))

    with open(path, errors="replace") as f:
        for line in f:
            if _FENCE.match(line):
                fenced = not fenced
            m = None if fenced else _HEADING.match(line)
            if m:
                flush()
                level, buf = len(m.group(1)), []
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, m.group(2).strip("# \n")))
            else:
                buf.append(line)
    flush()
    return out


def section_names():
    """-> [(note name, heading)] for every searchable section (used by scripts/eval_kb.py)."""
    return [(name, heading) for name, path in _files().items() for _, heading, _ in _sections(path)]


def crumb(name, trail, heading):
    """'kb/runbooks/outage.md › Runbook: something is out › STOP at 3: DNS failing'"""
    return " › ".join([name] + list(trail) + [heading or "(top)"])


def search(query, limit=5, shelf=None):
    """-> [(score, name, heading, text, trail)] best sections first. `shelf` keeps the search
    to one shelf (and its sub-shelves); an unknown shelf finds nothing. Word weights always come
    from all the notes, so a section scores the same with or without a shelf."""
    q = _tokens(query)
    if not q:
        return []
    shelf = _clean_shelf(shelf)
    docs = []
    for name, path in _files().items():
        for trail, heading, body in _sections(path):
            # Headings count three times (2026-12-29 on kb/search_eval.jsonl: top3 33 -> 34 with
            # the pointer-page weight; twice was the 2026-12-18 setting). The headings above (the trail) are shown, not scored:
            # scoring them was measured on kb/search_eval.jsonl (2026-12-18) and did not help
            # (top1 29/36 against 30/36 without), since every section of a note gains the same words.
            toks = _tokens(" ".join([heading] * 3) + " " + body)
            docs.append((name, heading, body, Counter(toks), len(toks), trail))
    if not docs:
        return []
    n = len(docs)
    avg = sum(d[4] for d in docs) / n
    df = Counter(t for d in docs for t in set(d[3]))
    k1, b = 1.4, 0.75
    scored = []
    for name, heading, body, tf, ln, trail in docs:
        s = 0.0
        for t in q:
            if tf[t]:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * ln / avg))
        s *= HUB_DOCS.get(name, 1.0)
        if s > 0 and not (shelf and not _on_shelf(name, shelf)):
            scored.append((round(s, 2), name, heading, body, trail))
    scored.sort(key=lambda x: -x[0])
    return scored[:limit]


def search_kb(query, limit=5, shelf=None):
    try:
        limit = max(1, min(int(limit or 5), 10))
    except (TypeError, ValueError):
        limit = 5
    files = _files()
    shelf = _clean_shelf(shelf)
    if shelf and not any(_on_shelf(name, shelf) for name in files):
        return f"ERROR: no shelf {shelf!r}. Shelves:\n{shelf_map(files) or '(none)'}"
    hits = search(query or "", limit, shelf)
    if not hits:
        where = f" on shelf {shelf!r} (leave shelf out to search everything)" if shelf else ""
        return f"No notes match {query!r}{where}. Shelves:\n{shelf_map(files) or '(none)'}"
    out = []
    for score, name, heading, body, trail in hits:
        snippet = re.sub(r"\n{3,}", "\n\n", body.strip())
        if len(snippet) > 900:
            snippet = snippet[:900] + " …"
        out.append(f"## {crumb(name, trail, heading)}  (score {score})\n{snippet}")
    return "\n\n".join(out) + "\n\nRead a whole note with read_kb(name)."


def read_kb(name):
    files = _files()
    if name not in files:
        return f"ERROR: no note {name!r}. Notes: {', '.join(sorted(files))}"
    with open(files[name], errors="replace") as f:
        return f.read()


NO_MATCH = "no match"


def crumb_of_search(args, result):
    """The audit breadcrumb for a search_kb call: where the answer was found (the first three
    paths, best first), or 'no match'. Paths and headings only, never note text."""
    if result.startswith("No notes match"):
        return NO_MATCH
    paths = [re.sub(r"\s+\(score [0-9.]+\)$", "", line[3:]) for line in result.splitlines()
             if line.startswith("## ")]
    return " | ".join(paths[:3]) or None


CRUMBS = {"search_kb": crumb_of_search}


def _shelf_hint():
    names = list(shelves())
    return f" One of: {', '.join(names)}." if names else ""


TOOL_SCHEMAS = [
    {"type": "function", "function": {"name": "search_kb",
        "description": "Search Loyd's notes and runbooks (how this stack is wired, past fixes, procedures). "
                       "Use BEFORE guessing about our own setup. Works offline.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "keywords, e.g. 'gpu1 vision worker port'"},
            "limit": {"type": "integer", "description": "max sections (default 5, max 10)"},
            "shelf": {"type": "string", "description": "optional: search one shelf only. Leave out to search "
                                                       "everything." + _shelf_hint()}},
            "required": ["query"]}}},
    {"type": "function", "function": {"name": "read_kb",
        "description": "Read one whole note from Loyd's knowledge base by the name search_kb shows.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "note name, e.g. kb/tokyo7.md"}}, "required": ["name"]}}},
]
IMPL = {
    "search_kb": lambda a, ro: search_kb(a.get("query", ""), a.get("limit", 5), a.get("shelf")),
    "read_kb": lambda a, ro: read_kb(a.get("name", "")),
}
