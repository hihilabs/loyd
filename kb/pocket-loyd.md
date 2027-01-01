<!-- source: claude -->
# Pocket Loyd: local-only Loyd on small devices (idea, not built — written 2026-12-05)

Andrew's idea: Loyd running entirely on the device in your hand, tuned for small
hardware. "Doomsday prepared, but the local intranet still exists." Built in modules
so other people can swap in their own tools, notes and tuning when the tech is shared.
Nothing below is built yet. Backlog items: "Pocket Loyd 1/n" in `BACKLOG.md`.

## What Loyd is (and why small devices are realistic)
Loyd is not "an LLM". It is three parts:
1. a **toolset** (kits: vetted commands with validated parameters, confirm gates, audit log),
2. **notes** (`kb/`, searched offline with BM25),
3. a **model** that picks which tool to run and words the answer.

The toolset is the valuable part. A small model does not need to be smart in general; it
needs to pick correctly from a short menu. So "tuning Loyd" means tuning tool choice on
Loyd's own tools, measured on Loyd's own tasks. See `kb/dspy.md` and the LoRA item.

## What already exists
- Offline detection and the OFFLINE banner (`claude_backend.online_status`).
- Brain policy `claude-first | local-first | auto` (`brain.py`).
- Offline notes search (`kb.py`, stdlib only).
- `netdiag` and `ops` kits; kit framework (`kits.py`, `kits/*.json`).
- A stdlib-only CLI (`cli.py`), so it should run in Termux (not tested yet).
- Trace recorder and ratings (`loydtrace.py`, `/good`, `/bad`, `scripts/export_training.py`).
- GPU modes on Tokyo7 (`gpumode.py`) for the "intranet brain" tier.

## Design

### Three brains, falling back in order
1. **Cloud** (Claude) when there is internet.
2. **Intranet** (an ollama on the LAN, e.g. Tokyo7) when the house network is up.
3. **On-device** (a small model through a local ollama / llama.cpp server) when alone.

The router in `brain.py` already has this shape; it needs the third rung and a
`local-only` policy that never tries the cloud.

### No-model mode (the real doomsday guarantee)
If no model can run (battery, heat, a very small device), the tools and notes must still
work: a menu of kit commands with prompts for their parameters, and plain `search_kb`.
The model is a convenience on top, never a dependency.

### Modules (the unit other people swap and tune)
Everything a deployment customises lives in data, not code, so a fork never edits core:

| Module | What it is | Where |
|---|---|---|
| **Kit** | a set of vetted commands | `kits/<name>.json` (exists) |
| **Pack** | offline reference notes for a topic | `packs/<name>/*.md`, indexed like `kb/` |
| **Profile** | which kits, packs, brain policy, model and tool limit a device uses | `profiles/<name>.json`, picked with `LOYD_PROFILE` |
| **Eval set** | tasks with the expected tool call, per kit | `evals/<kit>.jsonl` |
| **Adapter** | tuning for one kit: few-shot examples or a LoRA, with its eval score | `adapters/<kit>/` |

Rules that keep it shareable:
- **No identity in core.** Host names, container names, people and paths come from a
  profile or a kit, never a literal in Python (same rule as the hihi workmanship standards).
- **A kit ships with its eval set.** Anyone tuning for it measures on the same tasks, and
  an adapter records which eval version and score it was accepted on.
- **Small menus.** A profile caps how many tools the model sees (`max_tools`); fewer tools
  means fewer wrong picks on small models.
- **Private stays private.** Traces and adapters trained on a deployment's own data are
  never part of the shared repo; only kits, packs, eval sets and code are.

### Doomsday kits and packs (candidates)
- `lan` kit: who is alive on the intranet, what services answer, time sync check.
- `sync` kit: pull/push notes and repos between devices over LAN (git bundles or a local
  forge; fits the move off GitHub in `kb/leave-github.md`).
- `power` kit: battery, charge rate, temperatures, disk health.
- Packs: device manuals, network runbooks, maps, first aid, a Wikipedia subset. Large
  packs stay out of git (downloaded once, listed in the profile).

## Measuring (built 2026-12-05)
`python3 scripts/eval_tools.py --model <ollama model>` asks the model each task in
`evals/<kit>.jsonl` once and scores the tool it picks (and its must-have args), per kit.
It runs no tools, so it is safe anywhere an ollama is reachable. `--max-tools N` cuts the
menu to see what a smaller menu buys; `--no-core` leaves out run_shell and friends.
First sets: `ops` (16 tasks), `netdiag` (18). Scores so far (Tokyo7, GPU1 ollama, 34 tasks):

| model | menu | ops tool / tool+args | netdiag tool / tool+args | time | date |
|---|---|---|---|---|---|
| qwen2.5-coder:7b | all 28 tools | 16/16 · 15/16 | 17/18 · 16/18 | 19 s | 2026-12-05 |
| qwen2.5-coder:7b | cut to 8 | 16/16 · 16/16 | 18/18 · 17/18 | 20 s | 2026-12-05 |
| loyd-agent (qwen3.5:9b) | all 28 tools | 16/16 · 16/16 | 18/18 · 17/18 | 110 s | 2026-12-05 |
| loyd-agent (qwen3.5:9b) | cut to 8 | 16/16 · 16/16 | 18/18 · 17/18 | 80 s | 2026-12-05 |
| qwen2.5-coder:7b | pocket profile (19) | 16/16 · 16/16 | 17/18 · 16/18 | 18 s | 2026-12-05 |
| **qwen3.5:4b** (3.3 GB) | all 28 tools | 16/16 · 16/16 | 17/18 · 17/18 | 83 s | 2026-12-05 |
| **qwen3.5:4b** | cut to 8 | 16/16 · 16/16 | 18/18 · 17/18 | 65 s | 2026-12-05 |
| **qwen3.5:4b** | pocket profile (19) | 16/16 · 16/16 | 18/18 · 17/18 | 67 s | 2026-12-05 |
| **gemma4:e2b** (4.6 GB) | all 28 tools | 15/16 · 15/16 | 18/18 · 15/18 | 166 s* | 2026-12-05 |
| **gemma4:e2b** | cut to 8 | 16/16 · 16/16 | 18/18 · 15/18 | 57 s | 2026-12-05 |
| **gemma4:e2b** | pocket profile (19) | 16/16 · 16/16 | 18/18 · 15/18 | 75 s | 2026-12-05 |

\* includes loading the model for the first time.

What these do and don't show:
- Both current local models pick the right tool almost every time, so the kits work as a
  menu. With the full menu qwen2.5-coder made two slips (a port check instead of
  `netdiag_listening`; `get_container_status`, an accepted alternative, for an image
  question); with 8 tools it made none. That is one data point for "smaller menu, fewer
  mistakes", not proof.
- Every run missed the same task (net-02): `netdiag_triage` called without its optional
  `service`. Optional arguments are a weak spot; the tool description could say when to pass it.
- **Small models hold up.** qwen3.5:4b (3.3 GB) matches the 7–9B models: 33–34 of 34 on
  every menu, and its only misses are the shared net-02 and one triage-for-trace mix-up.
  It is the first candidate for the pocket model. gemma4:e2b picks the right tool as
  often but drops details: it left the record type off both "MX" and "TXT" lookups on
  every menu (31/34 tool+args at best).
- **A short menu also stops made-up tools.** On the pocket menu qwen2.5-coder:7b called
  `ops_listening`, a tool that does not exist (it wanted `netdiag_listening`). Loyd refuses
  unknown tools, so nothing ran, but it is a miss.
- **Speed is the other axis.** qwen2.5-coder:7b answers the 34 tasks in about 18 s;
  qwen3.5:4b and loyd-agent (both "thinking" models) take 65–110 s on the same GPU. On a
  phone that gap will be larger and matters as much as the score. Not measured on a phone.
- **Side question for the big model (Andrew, 2026-12-05):** loyd-agent (qwen3.5:9b, 6.6 GB)
  scores no better here than qwen3.5:4b at half the size, and is slower than
  qwen2.5-coder:7b. These easy tasks cannot show what the bigger model buys (multi-step
  work, reading long output, writing); that needs a harder eval set before changing what
  Tokyo7 pins.
- The sets are easy: one tool per task, phrased close to the tool descriptions. Harder
  sets (ambiguous asks, "no tool needed", multi-step) are needed before trusting a 100%.
- `--max-tools` keeps the expected tool and the first tools in menu order, which are kit
  tools, so `run_shell` is not in an 8-tool cut. Treat the cut scores as a best case.
- loyd-agent is about 5x slower per task than qwen2.5-coder for the same score here.

## Profiles (built 2026-12-05)
`LOYD_PROFILE=<name>` loads `profiles/<name>.json` (`profiles.py`). Each key is the default
for an env var Loyd already reads, so a variable set by hand still wins: `kits`,
`brain_policy`, `mode`, `model`, `ollama_url`, `tools` (core tools the model may see; kit
tools always stay) and `max_tools` (Loyd refuses to start above it). A tool left off the
menu is also refused if called. `brain_policy: local-only` (new) never tries the cloud.
Shipped: `pocket` = local-only, read-only, `ops` + `netdiag` + notes, 19 tools, no shell.
It names no model on purpose: that waits for scores from small models.

## No-model mode (built 2026-12-05)
Loyd can be used with no model at all: when no model is running, or the device cannot
run one, every tool is still there to drive by hand.
`loyd --no-model` (or `LOYD_NO_MODEL=1`) shows the tool menu as a numbered list
(`nomodel.py`). A number, a tool name or a fragment that matches one tool runs it: it asks
for each parameter, or takes them as `name=value` words. Any other text searches the
notes. `/menu` and `/run <tool> [name=value ...]` do the same inside a normal session.
Runs go through the usual executor, so the read-only rules, the y/N on writes and the
audit log all apply, and only tools on the current menu can be picked. With
`LOYD_PROFILE=pocket` that is 19 read-only tools and the notes, with no model contacted.

## Open questions (not answered yet)
- Which small model picks tools well enough on a phone. Not tested on any device; decide
  by score on the eval set, not by reputation.
- Whether Termux can run the model server alongside the CLI on Andrew's phone, and what it
  does to battery and heat.
- How small-model mistakes change the gates: the "double tool call" rough edge
  (`FINDINGS.md`) gets worse as models shrink, so read-only by default and confirm on
  every write matter more here.

## Order of work
1. **Measure first:** an eval-set format and a scorer for "did it pick the right tool",
   with a first set for `netdiag` + `ops` (also what the LoRA and DSPy items need).
2. **Profiles:** `LOYD_PROFILE` loading kits, brain policy, model and `max_tools`; a
   `pocket` profile (local-only, read-only, trimmed tools).
3. **No-model mode** in the CLI.
4. `local-only` policy and the intranet rung in `brain.py`.
5. Packs, then the doomsday kits, then adapters once scores exist to beat.
