#!/usr/bin/env python3
"""Write hihi's project cards to a folder that any LLM can open (2026-12-27).

One owner per step: hihi owns the knowledge, this writes it out, nobody edits the output.
No model is involved, so Loyd's box can run it on a timer. The folder is a git checkout
on Forge; Forge syncs it to GitHub, and a Claude project, OpenCode or Codex opened on it
reads CLAUDE.md / AGENTS.md at the start of every session.

  LOYD_BRAIN_CMD=... python3 scripts/export_folders.py OUT_DIR --projects 24,129,171

- Only the projects named are written. There is no "all": the output reaches GitHub, so a
  client or private project stays out until a person adds its id.
- A card holds the project's id, link, hard stops and memory titles. The memories
  themselves stay in hihi, one project_brief call away.
- Text that looks like a secret is withheld and named on stderr.
- hihi not answering leaves the old cards in place and exits 1.
- The output has no timestamps, so an unchanged project makes no commit.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hihibrain  # noqa: E402

SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:sk|pk|rk|ghp|gho|ghs|github_pat|glpat|xox[abpr]|hll|AKIA)[-_A-Za-z0-9]{12,}"
    r"|\bBearer\s+[A-Za-z0-9._-]{12,}|\b[a-f0-9]{40,}\b"
    r"|(?:password|passwd|secret|token|api[_ -]?key)\s*[:=]\s*\S{6,}", re.I)
WITHHELD = "(withheld: it looks like it holds a secret; read it in hihi)"
HEAD = "<!-- Written by Loyd from hihi. Do not edit: change it in hihi, the next run replaces this file. -->\n\n"


def clean(text, where):
    if SECRET.search(text or ""):
        print(f"withheld {where}: looks like a secret", file=sys.stderr)
        return WITHHELD
    return (text or "").strip()


def ask(tool, args):
    out = hihibrain.call(tool, args)
    try:
        return json.loads(out)
    except ValueError:
        raise RuntimeError(f"{tool}: {out[:200]}")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50] or "project"


def card(brief):
    pid, lines = brief["project_id"], []
    lines += [f"# {clean(brief['project'], 'name')} (hihi project {pid})", "", brief.get("url") or "", ""]
    if brief.get("description"):
        lines += [clean(brief["description"], f"project {pid} description"), ""]
    lines += [f"Before any work, call `project_brief` with project_id {pid}. hihi is right when this card disagrees.", "",
              "## Hard stops", ""]
    stops = brief.get("hard_stops") or []
    for s in stops:
        lines += ["### " + clean(s.get("title"), f"project {pid} stop {s.get('id')} title"), "",
                  clean(s.get("text"), f"project {pid} stop {s.get('id')}"), ""]
    if not stops:
        lines += ["None recorded.", ""]
    lines += ["## Latest memories", "", f"Read one in full with `project_brief(project_id={pid}, expand=<id>)`.", ""]
    for m in brief.get("memory_index") or []:
        title = clean(m["title"], f"memory {m['id']} title")
        lines.append(f"- {m['id']}: {title} ({m['updated']})")
    return HEAD + "\n".join(lines).rstrip() + "\n"


def write(path, text):
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    return True


def export(out_dir, ids):
    """Write the cards. Returns (changed file names, failed project ids)."""
    cards = os.path.join(out_dir, "projects")
    os.makedirs(cards, exist_ok=True)
    keep, index, changed, failed = set(), [], [], []
    old = {int(n.split("-", 1)[0]): n for n in os.listdir(cards) if re.match(r"\d+-.*\.md$", n)}
    for pid in ids:
        try:
            brief = ask("project_brief", {"project_id": pid})
            name, body = f"{pid}-{slug(brief['project'])}.md", card(brief)
        except (RuntimeError, KeyError, TypeError) as e:
            print(f"project {pid} not updated: {e}", file=sys.stderr)
            failed.append(pid)
            if pid in old:
                keep.add(old[pid])
                index.append((old[pid][:-3], old[pid]))
            continue
        keep.add(name)
        index.append((f"{brief['project']} (id {pid})", name))
        if write(os.path.join(cards, name), body):
            changed.append(name)
    for name in old.values():
        if name not in keep:                                # renamed, or taken off the list
            os.remove(os.path.join(cards, name))
            changed.append(name)
    rules = open(hihibrain.RULES_FILE, encoding="utf-8").read().strip()
    front = (HEAD + "# Start here\n\n" + rules + "\n\n## Projects\n\n"
             + "\n".join(f"- [{label}](projects/{name})" for label, name in index) + "\n")
    for name in ("CLAUDE.md", "AGENTS.md"):                 # Claude reads the first, OpenCode and Codex the second
        if write(os.path.join(out_dir, name), front):
            changed.append(name)
    return changed, failed


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write hihi project cards for LLM project folders")
    ap.add_argument("out_dir")
    ap.add_argument("--projects", required=True, help="comma-separated hihi project ids; only these are written")
    a = ap.parse_args(argv)
    changed, failed = export(a.out_dir, [int(p) for p in a.projects.split(",") if p.strip()])
    print(f"{len(changed)} files changed" + (f", {len(failed)} projects not updated" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
