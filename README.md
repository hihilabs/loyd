# Loyd

A self-hosted dev/ops assistant for the hihilabs stack (Tokyo7 + the VPS). Loyd is
**strong tools + tight scaffolding** — the model just routes:

| Piece | What it is |
|---|---|
| `tools.py` | The tools: `run_shell`, `read_file`, `get_container_status`, and the operator writes `write_file` / `restart_container` / `prune_images`. Act locally or on `LOYD_REMOTE` over SSH. Read-only rules, a catastrophic-command backstop, output trimming, audit. |
| `cli.py` (`loyd`) | Terminal assistant. Cloud Claude by default, the local Ollama model (qwen2.5-coder:7b) as fallback (`LOYD_BRAIN_POLICY=claude-first\|local-first\|auto`, see `brain.py`); y/N confirm on every write. |
| `loyd_mcp.py` | The same tools over remote MCP, with OAuth, for claude.ai / the Claude apps / Desktop / VS Code. |
| `audit.py` | One JSON line per tool call: who, what, outcome, and for a notes search a breadcrumb of where the answer was found. `scripts/audit_repeats.py` reads it for repeated calls and searches that found nothing. |
| `kb.py` + `kb/` | Notes and runbooks Loyd searches (`search_kb`, `read_kb`) — how the stack is wired, past fixes, procedures. Works offline. Add a note: drop a `.md` in `kb/` with `<!-- source: human -->` on line 1. A folder is a shelf (`_shelf.txt` labels it; `search_kb(shelf=...)` narrows to it) and results show the path down to the section. `scripts/eval_kb.py` scores the search on `kb/search_eval.jsonl`. See `kb/crate-labels.md`. |
| `loydtrace.py` | Opt-in traces (`LOYD_TRACE_DIR`) of each answer for evaluation; rate with `/good` `/bad`. `scripts/export_training.py` exports only local-model answers a person rated good — never Claude output. |
| `gpumode.py` + `scripts/gpu_mode.sh` | Operator-only `gpu_mode` tool (status / online / offline): shares the GPU between vision and Loyd's big model, dry run first, y/N on apply, never pauses vision. On with `LOYD_GPU_MODE_CONFIG` (`deploy/gpu-mode.env.example`); `LOYD_GPU_MODE_STATE` makes the local brain send the short keep-alive in `online`. The CLI suggests `/gpu offline` when Claude is unreachable (`/gpu online` when back) and never switches by itself. |
| `profiles.py` + `profiles/` | `LOYD_PROFILE=pocket` loads a device profile: kits, brain policy, mode, model and a trimmed tool menu, as defaults that hand-set variables override. `scripts/eval_tools.py` scores a model on picking the right tool (`evals/`). See `kb/pocket-loyd.md`. |
| `nomodel.py` | `loyd --no-model`: the tools and notes with no model at all. Pick a tool by number or name, answer its questions, or type text to search the notes. Same gates and audit log. |
| `auditkit.py` | Scope-gated network audit tools for authorized client audits (`audits/README.md`). |
| `judge.py` + `judge_questions.py` | Typed judgments with real probabilities, Jev-style but on our own GPUs: `noul` (is this true?), `choice`, `score`, read off the model's next-token logprobs (text on Loyd's card, images on the vision card). Every answer is logged; `outcome()` records the truth when it turns up and `calibrate()` refits per question, so 0.8 comes to mean right 80% of the time on our data. Judgments come from the model, decisions stay in code. `scripts/judge_golden.py` teaches it camagent's "is this the nameplate?" from the golden set. Env: `LOYD_JUDGE_DB`, `LOYD_JUDGE_{TEXT,VISION}_{URL,MODEL}`. |
| `gui.py`, `gui/` | The Loyd window: projects on this box, in Hi Hi and on other Loyds, each with a terminal and Loyd, on a desktop or installed on a phone. Local model only; changes ask first. |
| `services.py` | Task services for the Loyd window's **Connect a service**: Google Tasks (your own free Google app, signed in through the browser) and Todoist (one token). Their lists show as projects; adding or ticking a task changes it there. Keys stay on the box. Adding a service is one class with five methods. |
| `localbrain.py` | Loyd's own memory for a box outside Hi Hi: projects, memories, notes, tasks, handoffs and gaps in one SQLite file (`LOYD_BRAIN_DB`), with the same tool names as the Hi Hi brain. Off unless set; `LOYD_BRAIN_CMD` (joining the hive) always wins. |
| `brainfile.py` | That file's version and its steps from one version to the next, each in one transaction and only after a checked backup; backup, check and restore (Export and Restore in the window). A new table or column is a new step here, never an edit to a shipped one. |
| `tailshare.py` | Tailscale handshake for room invites. A friend's room link is this Loyd's Tailscale address, so it opens only once the machine is shared with their Tailscale account. With a Tailscale key kept on the box (an OAuth client with two scopes, or an API token), Loyd makes a one-time share link per invite and says when the friend accepted. It never changes Tailscale's access rules. |
| `circle.py` | Backup circle: friends who lend space keep a sealed copy of your memory file on their Loyd (whole copies, sealed on your box with a key from a recovery code shown once); get it back on a new box with the code and one friend's address. The door is `/circle/api/` on the window's server. |
| `myweek.py` | My week, the starter project every Loyd gets: a Monday morning report on the phone's health (battery, storage, updates, screen time) and the owner's own (steps, sleep, resting heart rate, workouts from Health Connect, via Loyd), built by plain rules with no model. Daily totals only, never shown to a read-only caller. |
| `lookat.py` | Inspect: what one link or file is, for a room's Ask Loyd and the `inspect_link` tool. A link's site, tracking tags, title and first words (fetched only from public addresses, each redirect checked); a file's real kind by its first bytes, a picture's size, a text file's start. The local model adds a few sentences with no tools in reach, so words in a page or file are only described. Nothing is stored. `LOYD_INSPECT=off` stops the fetch and the model. |
| `weather.py` | Weather and snow briefs: home (today, tomorrow, heads-ups for hard freeze, icy roads, wind, big snow; daylight gained) and watched ski areas (new snow, next 3 days, base, wind, freezing level, powder-day flag). Open-Meteo forecasts and OpenStreetMap ski areas, both free and keyless; only a place's rounded spot leaves the box, and only once one is saved. Places are never shown to a read-only caller. `LOYD_WEATHER=off` turns it off. |
| `nearby.py` | The Loyds near this one, for the Loyd app's **Add a Loyd** page. It asks the Tailscale on its own computer which machines are on your account or shared with you (through the helper on the computer, names and addresses only), then knocks on each to see whether a Loyd answers. Yours are added with one tap; somebody else's can be asked, and its owner says yes or no (`boards.py`, asks). Only the people who run a Loyd are told what it sees. `LOYD_NEARBY=off` turns it off. |
| `share.py` | A read-only copy of named projects, as one file for someone else to audit. See `deploy/standalone/README.md`. |
| `kits.py` + `kits/*.json` | Declarative tool kits: vetted commands with validated params, per project (`LOYD_KITS=ops,hihilabs`). Write commands are confirm-gated; unverified commands stay hidden. |

**A Loyd of your own** (any Linux box or Proxmox VM, own memory, own local model, no Hi Hi
needed): `cd deploy/standalone && ./up.sh`. See [deploy/standalone/README.md](deploy/standalone/README.md).
Step-by-step for Ubuntu, Windows and servers, with the Loyd app and the hive: **[How to: a Loyd of your own](deploy/HOWTO.md)**.

```bash
./install.sh                     # CLI: puts `loyd` on your PATH
loyd "is plex up and how full is /mnt/user?"
loyd                             # interactive; /help, /audit, /local, /update
```

- **One-page map: what you can ask for, which way to run it, where things live:** [MAP.md](MAP.md)
- **MCP server, connectors, OAuth, security model:** [MCP.md](MCP.md)
- **Design decisions + model testing:** [FINDINGS.md](FINDINGS.md)
- **What's next:** [BACKLOG.md](BACKLOG.md)
- **Tests:** `pip install -r requirements-mcp.txt pytest httpx && pytest -q tests/` (CI runs them on every push)

Key env: `LOYD_KITS`, `LOYD_MODE` (`readonly` | `operator`), `LOYD_REMOTE` / `LOYD_REMOTE_PORT`,
`LOYD_REMOTE_READONLY`, `LOYD_READONLY_USER`, `LOYD_AUDIT_LOG`, `ANTHROPIC_API_KEY`, `LOYD_CLAUDE_MODEL`
(default `claude-opus-5-5`), `LOYD_CLAUDE_EFFORT` (`high`), `LOYD_OFFLINE` (`1` force local, `0` skip the probe), `OLLAMA_URL`, `OLLAMA_AI_MODEL`.

## Licence

Loyd is free software under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0).
You may use, change and share it. If you change it and let other people use your copy over a
network, you must offer them your source too.
