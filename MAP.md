# Loyd at a glance

A one-page map: what you can ask for, which way of running Loyd fits, and where each
thing lives. Details are in the linked files. Keep this page short; when something new
ships, add a row here in the same change.

## Use-case menu: "I want to…"

| I want to… | Do this | More |
|---|---|---|
| ask a question about the stack | `loyd "is the disk full?"` | `README.md` |
| chat with it | `loyd`, then `/help` | `cli.py` |
| use it from the Claude apps / VS Code | connect the MCP server | `MCP.md` |
| check a host: disk, memory, GPUs, containers, logs | just ask; the `ops` kit answers | `kits/ops.json` |
| find out why the network is down | "the internet is out": `netdiag_triage` walks the layers | `kits/netdiag.json` |
| look something up in our notes | ask, or `/run search_kb query=...` | `kb/`, `kb.py` |
| run a long job and come back later | ask for it "in the background" (`run_in_tmux`, `job_output`) | `MCP.md` "Long jobs and tmux" |
| see what Loyd did | `/audit`, or the `audit_tail` tool (operators) | `audit.py` |
| change something (write a file, restart a container) | operator mode; every write asks y/N in the CLI | `tools.py`, `MCP.md` "Security model" |
| archive, rename or delete a project or a task in Loyd's own memory | ask Loyd (`update_project`, `delete_project`, `delete_task`, `delete_item`); a copy of the memory is kept before anything is removed | `localbrain.py` |
| let Loyd in the window work without asking first, or put the limits back | `LOYD_ASK`: `elsewhere` (default), `never`, `changes` | `gui.py` (`loyd_asks`) |
| work with no internet | nothing to do: it falls back to the local model | `brain.py`, `kb/pocket-loyd.md` |
| never use the cloud at all | `LOYD_BRAIN_POLICY=local-only` | `brain.py` |
| run on a small device | `LOYD_PROFILE=pocket loyd` | `profiles/pocket.json` |
| run a Loyd of my own, no Hi Hi needed | `deploy/standalone/up.sh`: own memory, own local model | `deploy/standalone/README.md` |
| click an icon on an Ubuntu desktop to set up and run Loyd | `deploy/desktop/install.sh`, then **Loyd** in the app grid | `deploy/desktop/hihi` |
| use llama.cpp, vLLM or LM Studio as the model | `LOYD_LLM_API=openai` | `loyd_core.py` |
| let someone else audit my projects, read-only | `share.py`, or **a** in the Loyd app: one file, they never connect to this box | `deploy/standalone/README.md` |
| use the tools with no model at all | `loyd --no-model`, or `/menu` and `/run` | `nomodel.py` |
| share the GPU between vision and Loyd's big model | `/gpu status`, `/gpu offline`, `/gpu online` | `gpumode.py`, `scripts/gpu_mode.sh` |
| read or write hihilabs project memory | the brain tools (`project_brief`, `create_project_memory`, …) | `hihibrain.py`, `MCP.md` |
| use an AMD Radeon or Intel Arc card (not just NVIDIA) | automatic: `deploy/standalone/gpu.sh` picks CUDA, ROCm, Vulkan or CPU | `deploy/standalone/README.md` (Graphics cards) |
| have Hi Hi send work to a Loyd on another box | `hivenode.py` (the `hive` service, or **Join the Hi Hi hive** in the app) | `deploy/standalone/README.md` |
| keep project memory on this box instead | `LOYD_BRAIN_DB=<file>`: the same tools in SQLite | `localbrain.py` |
| back up, export or restore that memory | **Memory** in the Loyd window, or `python localbrain.py backup` / `restore` | `brainfile.py`, `deploy/standalone/README.md` (Your memory is safe across updates) |
| keep a sealed copy of that memory on a friend's Loyd, or hold one for them | `docker compose exec gui python circle.py help` (start, add, push, restore / lend, stop-lending) | `circle.py` |
| a weekly report on my phone and my health | **My week** (every Loyd has it); ask "how was my week"; allow health data in the Loyd app's Phone screen | `myweek.py`, `deploy/android/README.md` |
| weather at home and snow on my mountains | My week page, **Outside**: Set up weather (home, then ski areas within a distance or picked); or ask "how is the skiing"; the Monday report gets the week ahead; `LOYD_WEATHER=off` stops every call | `weather.py` |
| fix a note I wrote in a room, or look at a link or file before opening it | in a room: **Edit** on your own note or hot link; **Inspect** on a link or file shows it there (where it goes, tracking tags, the picture or the words), and **Ask Loyd to look** sends that one item to your own Loyd; or ask "what is this link"; `LOYD_INSPECT=off` stops the fetch and the model | `lookat.py`, `gui/locked.js`, `deploy/android/README.md` |
| let the people in a room ask Loyd about it | the room's maker ticks **Allow help** in the room (off at first); Loyd answers from the room's notes alone, with no tools; `LOYD_ROOM_HELP=off` stops it for every room | `roomhelp.py` |
| get a yes/no with a real probability | the judge (`noul`, `choice`, `score`) | `judge.py`, `judge_questions.py` |
| audit a client's network (with written permission) | the `audit` kit and its scope file | `auditkit.py`, `audits/README.md` |
| add vetted commands for a project | write a kit | `kits.py`, any `kits/*.json` |
| set Loyd up for a kind of device | write a profile | `profiles.py` |
| measure a local model before trusting it | `python3 scripts/eval_tools.py --model <name>` | `kb/tuning.md` |
| make the local model better | follow the tuning ladder | `kb/tuning.md` |
| rate an answer for later tuning | `/good` or `/bad` (needs `LOYD_TRACE_DIR`) | `loydtrace.py` |
| update Loyd on a server safely | `deploy/deploy.sh <ref> --dry-run`, then for real | `kb/runbooks/deploy-loyd-mcp.md` |
| see what is planned | `BACKLOG.md` | |

## Three ways to run it

| Way | Start it | Who decides | Good for |
|---|---|---|---|
| **CLI** | `loyd` | a model picks tools; you approve writes | daily use at a terminal or over SSH |
| **MCP server** | `loyd_mcp.py` | Claude (apps, Desktop, VS Code) picks tools; per-user tokens, read-only or operator | using Loyd from a phone or another machine |
| **Window** | `gui.py` | the local model picks tools; he asks you only before a change on another machine (`LOYD_ASK`) | your projects, machines and Loyd on a desktop or a phone |
| **No model** | `loyd --no-model` | you pick tools from a menu | no cloud, no GPU, or when you just know what you want |

## Which brain answers

```
              LOYD_BRAIN_POLICY
 claude-first (default)   Claude ──unreachable──▶ local model
 local-first              local model ──error / empty / step limit──▶ Claude
 auto                     local model answers one YES/NO: routine? ──▶ local-first, else claude-first
 local-only               local model, always; the cloud is never tried
 (--no-model)             nobody: you drive the tools
```

Every path uses the same tools, the same y/N on writes and the same audit log.

## How a question becomes an action

```
 you ──▶ brain (Claude or local) ──▶ picks a tool from the menu ──▶ gate ──▶ run ──▶ audit log
                                        │                            │
                                 kits + core tools            read-only rules,
                                 (trimmed by a profile)       y/N on writes
```

- **Menu** = core tools (`tools.py`) + the kits in `LOYD_KITS` + notes search. A profile can trim it (`LOYD_TOOLS`, `LOYD_MAX_TOOLS`).
- **Gate**: read-only callers can't write or run changing commands; operators confirm each write.
- **Acts on** this machine, or on `LOYD_REMOTE` over SSH.

## Where things live

| Folder / file | What is in it |
|---|---|
| `tools.py`, `kits.py`, `kits/` | the tools: core ones, and kits of vetted commands |
| `cli.py`, `nomodel.py` | the terminal app, and its no-model mode |
| `loyd_core.py`, `claude_backend.py`, `brain.py` | the local agent loop, the Claude agent loop, the router between them |
| `loyd_mcp.py` | the MCP server (OAuth, tokens, rate limit) |
| `deploy/desktop/hihi-app` | shows the Loyd window as a desktop app, no browser needed, with this Loyd's own ideas and rooms as a second tab (/#ideas) and a Schedule tab (Hi Hi, Google, Outlook, Proton or any calendar address); `hihi-window` starts it |
| `deploy/desktop/hihi-alerts` | Hi Hi's reminders as desktop notifications, window open or not; `hihi-window alerts` turns it on |
| `gui.py`, `gui/` | the Loyd window: projects here, in Hi Hi and on other Loyds, with a terminal, for desktop and phone |
| `codeview.py`, `gui/code.js` | the window's code view: a folder, a file, or what changed, on any machine open to Loyd; looks only |
| `roomhelp.py` | Allow help: a room's switch (its maker only, off at first) that lets the people in it ask this Loyd about the room. The asker's window sends the notes it opened; Loyd answers from those alone (no tools, nothing kept, sizes only in the audit log), a set number of questions an hour |
| `liveterm.py`, `gui/live.js` | the live terminal in a room: a real shell on this computer (xterm.js, `gui/xterm*`, MIT), for an operator with changing things on. The owner can show it in the project's room for everyone there to watch, or open a sandbox (bubblewrap, only the project's folder) for one friend to type in; friends use their room sign-in (boards/<room>/terminals under the board API) `gui/watch.js` is the watching code, shared with `gui/roomterm.html`: the page the Loyd app opens for one terminal from a room's Terminal tab (`TermActivity`), signed in through the app's own bridge |
| `deploy/desktop/loyd-work`, `gui/work.js` | Claude Code (or Pi, on a local model or a plan, in a bubblewrap jail) at work in a room: one job at a time on a copy (a worktree on its own branch) of a repository in your code folders; See changes, Keep or Drop. Also the room's code view, editing (Edit, then Save; only a file unchanged since you opened it, never key files or hihilabs' code) and live terminal on your real code folders ("Your computer"; the terminal is off until you switch it on, and its pseudo-terminal is handed to the window over the socket). Runs on this computer as you, beside hihi-helpers; never hihilabs' code `hihi-window` keeps it, and `hihi-helpers`, as systemd user services where there is systemd, so they are back after the computer restarts; a room says "Not connected" when it is away |
| `services.py` | task services in the window (Connect a service): Google Tasks and Todoist lists as projects, one shape for adding more |
| `gui/qr.js` | QR codes drawn in the window itself (the invite wizard's codes to scan): an invite link is a secret, so it is never sent anywhere to be drawn |
| `tailshare.py` | the Tailscale handshake for room invites: with a Tailscale key kept on the box, each invite goes out with its own one-time link that shares this machine with the friend (they stay on their own Tailscale), and Invite shows when they accepted. The owner connects it in the window; the Loyd app and a room in the window ask through the board API (`boards/<room>/invites/<invite>/share`) |
| `profiles.py`, `profiles/` | device profiles |
| `gpuload.py` | "is the GPU busy?" without counting Loyd's own model |
| `nearby.py` | the Loyds near this one, for the Loyd app's Add a Loyd page: the Tailscale on this computer lists the machines (helper op `tailnet`), a knock on each one's open app door (`api/app`) says which run Loyd, and the board API hands the list to the people who run this Loyd (`nearby`). Asking to connect is in `boards.py`: `ask`, `ask/state`, `ask/drop` before any sign-in, `asks` and `asks/<id>` for the owner, `api/boards/asks` in the window |
| `kb.py`, `kb/` | notes and runbooks, searched offline |
| `audit.py`, `loydtrace.py` | what was run; what was asked and answered (opt-in) |
| `evals/`, `scripts/eval_tools.py` | test tasks and the scorer for "did it pick the right tool" |
| `judge.py`, `judge_questions.py` | typed judgments with probabilities |
| `gpumode.py`, `scripts/gpu_mode.sh` | GPU sharing between vision and Loyd |
| `synth.py` | the Lysergic synth on this computer, through `deploy/desktop/hihi-synth` (off unless `LOYD_SYNTH=on`) |
| `hihibrain.py` | pass-through to hihilabs project memory (the hive) |
| `localbrain.py` | the same memory tools on this box, in SQLite (standalone) |
| `hivenode.py` | a standalone Loyd checking in with Hi Hi as a worker and answering its ai_task jobs |
| `auditkit.py`, `audits/` | scoped network audits |
| `deploy/`, `install.sh` | safe deploy script, service file, CLI installer |
| `deploy/standalone/` | one-command Loyd of his own: compose file, start script, setup; `deploy/standalone/gpu.sh` picks the graphics card |
| `tests/` | the test suite (`python -m pytest -q tests/`) |

## Settings you will actually touch

| Variable | What it does |
|---|---|
| `LOYD_PROFILE` | load `profiles/<name>.json` as defaults for the rest |
| `LOYD_BRAIN_POLICY` | `claude-first`, `local-first`, `auto`, `local-only` |
| `LOYD_MODE` | `readonly` (default) or `operator` (the standalone profile's choice since 2027-01-02) |
| `LOYD_ASK` | when Loyd in the window asks you first: `elsewhere` (default: only before a command or change on another machine), `never`, or `changes` (every change, and he only looks at other machines) |
| `LOYD_KITS` | which kits to load, e.g. `ops,netdiag` |
| `LOYD_TOOLS`, `LOYD_MAX_TOOLS` | trim and cap the tool menu |
| `OLLAMA_AI_MODEL`, `OLLAMA_URL` | the local model and where it is served |
| `LOYD_LLM_API` | `ollama` (default) or `openai` for llama.cpp, vLLM, LM Studio, Basalt |
| `LOYD_LLM_THINK` | `off` asks a thinking model to answer straight away (faster on a CPU) |
| `LOYD_NUM_CTX` | context window asked of Ollama, in tokens (8192; the standalone profile uses 16384) |
| `LOYD_HIDE_MISSING` | `on` leaves tools off the menu when their program (docker, dig...) is not installed where Loyd runs, or they would describe his container |
| `LOYD_BRAIN_DB` | Loyd's own memory file; ignored when `LOYD_BRAIN_CMD` joins the hive |
| `LOYD_BRAIN_BACKUPS` | backups of that file kept for each reason (10), in a backups folder beside it |
| `LOYD_BRAIN_UPLOAD_MB` | biggest file Restore takes from the window (512) |
| `LOYD_REMOTE` | act on another host over SSH |
| `LOYD_NO_MODEL=1` | same as `--no-model` |
| `LOYD_OFFLINE=1` | treat the cloud as unreachable |
| `LOYD_TRACE_DIR` | record answers so they can be rated |
| `LOYD_AUDIT_LOG` | where the audit log goes (`off` disables) |

The MCP server has its own (`LOYD_MCP_*`): see `MCP.md`.

## Docs index

| Read | For |
|---|---|
| `README.md` | what each piece is, install, first run |
| `MAP.md` | this page |
| `MCP.md` | the MCP server: security, connecting clients, OAuth, tokens |
| `FINDINGS.md` | design decisions and model testing |
| `BACKLOG.md` | what's next, and what is done |
| `kb/tuning.md` | measuring and tuning the local model |
| `kb/pocket-loyd.md` | Loyd on small devices: profiles, no-model mode, model scores |
| `kb/dspy.md` | the DSPy idea |
| `kb/tokyo7.md` | how the home server is wired |
| `kb/runbooks/` | outage and deploy procedures |
| `kb/leave-github.md` | the plan to move off GitHub |
