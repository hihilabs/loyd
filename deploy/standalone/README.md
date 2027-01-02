# A Loyd of your own

One command gives you a working Loyd on any Linux box or Proxmox VM (amd64 or arm64):
his own memory, his own local model, a sample project, and an MCP server your Claude,
opencode or VS Code can connect to. No Hi Hi account, no cloud model, no API key.
Joining the Hi Hi hive later is a setting, not a reinstall.

## What you get

| Part | Where it lives | Notes |
|---|---|---|
| **Memory**: projects, memories, notes, tasks, handoffs, gaps | `data/brain.db` (SQLite) | Same tool names as Hi Hi (`project_brief`, `create_project_memory`, `log_handoff`, …). Starts with a sample project. |
| **Local model** | the `ollama` container, models in `models/` | `qwen3.5:4b` (3.3 GB) by default. Runs on the CPU; uses an NVIDIA, AMD Radeon or Intel Arc card if Docker can reach one (below). |
| **Tools** | inside Loyd's container | notes search, a shell, `ops` and `netdiag` kits. He may change things there without asking (see "What Loyd may do" below). |
| **MCP server** | `http://127.0.0.1:8848/mcp/` | Bearer token from `.env`. Every call goes in `data/audit.jsonl`. |
| **Terminal chat** | `docker compose exec loyd loyd` | Talks to the local model only, never the cloud. |
| **Window** | `http://127.0.0.1:8849/` | Projects, a terminal and Loyd, on this computer or your phone (below). |
| **Your notes** | `data/notes/*.md` | Loyd searches them with `search_kb`. |

## Start it

You need Docker with the Compose plugin. Then:

```bash
git clone https://github.com/hihilabs/loyd.git
cd loyd/deploy/standalone
./up.sh
```

`up.sh` makes `.env` with a fresh token (only the first time), adds the graphics card if
Docker can use one (see Graphics cards), builds and starts everything, and checks Loyd answers. The model downloads in the
background: `docker compose logs -f model-pull` shows it. Memory and MCP work right away;
the terminal chat works once the download ends.

Try: `docker compose exec loyd loyd "what projects do you know about?"`

## Or click an icon (Ubuntu desktop)

```bash
curl -fsSL https://raw.githubusercontent.com/hihilabs/loyd/main/deploy/desktop/install.sh | bash
```

This puts **Loyd** in your app grid (no sudo). Click it: the first time it checks Docker
(and NVIDIA's container toolkit, for an NVIDIA card) and offers to install what is missing (asking before every
`sudo`), then starts Loyd. After that it opens a menu: talk to Loyd, ask one thing, how to
connect, update, logs, stop, start.

## Graphics cards

`gpu.sh` picks how the model reaches the card, and `up.sh` and the Loyd app write the
choice to `.env` (`LOYD_GPU`, `LOYD_GPU_NAME`, `COMPOSE_FILE`):

| Card | How | Compose file | Needs on the host |
|---|---|---|---|
| NVIDIA | CUDA | `compose.cdi.yml` when Docker lists `nvidia.com/gpu=all`, else `compose.gpu.yml` | NVIDIA driver + NVIDIA container toolkit |
| AMD Radeon RX 6800 and newer, with ROCm | Ollama's ROCm build (`ollama/ollama:rocm`) | `compose.amd.yml` | AMD's ROCm driver (`/dev/kfd` exists) |
| Other AMD Radeon, or AMD without ROCm | Vulkan | `compose.vulkan.yml` | nothing: Linux's own driver |
| Intel Arc | Vulkan | `compose.vulkan.yml` | nothing: Linux's own driver |
| none, or the graphics built into a CPU | CPU | none | nothing |

With `compose.gpu.yml`, a systemd reload (Ubuntu updates do one) can take the card away from a
running container, and the model then falls back to the CPU: Stop and Start Loyd to get it back.
`compose.cdi.yml` avoids that. An older install moves to it on Update in the Loyd app.

Force a choice with `LOYD_GPU=cpu|nvidia|amd|vulkan ./up.sh` on a new install. In the Loyd
app, Update (pick 4) looks again and offers a card that became usable (say ROCm was
installed). Two cards on one box? Pick the Vulkan one by number with
`GGML_VK_VISIBLE_DEVICES` in `compose.vulkan.yml`. Fedora and other SELinux systems may need
`sudo setsebool container_use_devices=1` for AMD. A Proxmox VM needs the card passed through
to it first.

On Windows, Docker Desktop lends containers NVIDIA cards only, so the Loyd app runs the
model in Ollama for Windows for an AMD Radeon or Intel Arc card (it offers to install it)
and points Loyd at `http://host.docker.internal:11434`.

## The window, on this computer and your phone

`hihi-window` (or the **Loyd Window** icon) opens it signed in, as an app of its own
(`deploy/desktop/hihi-app`: GTK and WebKitGTK, which Ubuntu desktops normally have). Where
those are missing it opens in a browser and says what to install; `HIHI_BROWSER=1` always
uses the browser. Without a desktop:
`docker compose exec gui python gui.py code` prints a one-time code for
`http://127.0.0.1:8849/`. Your Loyd token signs in too.

- **Left:** projects on this computer, in Hi Hi if this box joined its memory
  (`LOYD_BRAIN_CMD`), and on every machine you connect.
- **Middle:** a terminal for each project or machine. Plain text asks Loyd, who already
  knows the open project. `Ctrl+J` or `!` runs a shell command. `/` lists the rest.
- **Right:** the project's hard stops, tasks, memory and notes.

**Code** (a button on each project and machine, or `/code`) shows files and what changed since the last
commit, on this computer or any machine you connected. A project can point to its folder on one of
them. It only looks. Files that usually hold keys (`.env`, `*.pem`, `.ssh`) stay closed, and it needs
an operator sign-in, as the shell does.

The window keeps itself up to date while you can see it: this computer every 30 seconds, places
over the network every 2 to 3 minutes. Sub-projects fold under their parent, which shows their
numbers with its own. Loyd's answers appear as he writes them, and Stop stops him. A shell command
on this computer shows its output as it runs; it keeps going if you close the window (not if Loyd
restarts), and opening the window again picks it back up.

**Shared with your phone:** in a Hi Hi project, what you ask and what Loyd answers goes into the
project's thread in Hi Hi, the same one the phone app opens, and what was said there shows here.
Tool output stays on this computer. The window looks for news when you come back to it and every
3 minutes. If Hi Hi is away, your talk is kept here and sent later. `/clear` starts a new thread on
both. It needs a Hi Hi with the `chat` door verb. The Hi Hi key acts as one person, so talk is
shared only when this box has one operator; with more, name the one with `LOYD_GUI_CHATS=<name>`
(`off` shares nothing).

**What it remembers:** the tabs you had open and what you said to Loyd in each, everywhere else on
this computer only, in his memory file (`chats` in `LOYD_BRAIN_DB`) and `data/gui-prefs.json`. Each person sees
only their own. `/clear` starts a terminal fresh, `/find` searches old talk too, and `/forget`
deletes what was said in that terminal.

**Loyd at work** (under Hi Hi, or `/loyd`) shows what he is doing there by himself: now, next,
what waits on a person, what he found while idle, and the picker's report when one is ready. It
needs a Hi Hi that shares `loyd_status` through its brain door. It only shows; you answer on Today.

**Give to Loyd**, beside each open task in a Hi Hi project, hands that task to him; the button then
says "Loyd has it", and tapping it again takes the task back. If the task doesn't say when it is
done, the window asks for one line (you can skip it). It won't take a task from another person.
It needs a Hi Hi that shares `give_to_loyd`, and an operator sign-in.

**Connect a service** is one button for everything the window can show next to your own
projects: Hi Hi (suggested), Google Tasks, Todoist, or another machine running Loyd. A task
service's lists show as projects and its tasks as tasks; adding or ticking one here changes it
there too, and a task there is only open or done. Keys stay in `data/gui-places.json`.

- **Google Tasks** (free) needs your own free Google app, once: at console.cloud.google.com
  make a project, turn on the Google Tasks API, fill in Google Auth Platform (External, you
  as a test user), then **Publish** it (in Testing Google signs you out every 7 days), and
  create a client of type **Desktop app**. Paste its ID and secret; Google opens in your
  browser and comes back to this computer by itself. On a phone, or when the browser can't
  reach the box, paste the address the browser landed on. **Sign in again** is on the
  service's page.
- **Todoist** (free plan): paste the API token from Settings, Integrations, Developer.

**Hi Hi** in that list opens a project someone shared with you in Hi Hi: its tasks, memory and
notes, and you can add to each. Sign in at `https://hihilabs.xyz/workers/link/`, choose
**Get a partner key** for the project, and paste it in; a key covers one project. What you
add there is seen by the people on it. Your own projects stay on this box. A key that can
only read shows no Add buttons, and Loyd asks before he writes anything there.

**Ideas** is a board for this box: drop a thought or a public link, your local model says whether
it looks worth doing (an opinion, not a fact check), keep notes under it, shelve it with a date to
look again, or make it a task. It lives in `data/brain.db`.

**What next** shows the next event and one task. Start a message with
"dump", say everything on your mind, and each thing is filed as an event, a task (in Inbox) or an idea. The calendar is this box's own and starts empty; it does not yet
read Google or other calendars, and it sends no reminders.

**A machine running Loyd**, in the same list, takes any Loyd's MCP address and a token from its `LOYD_MCP_TOKENS`.
The token is kept in `data/gui-places.json`, readable only by you. Give this window a
read-only (`r`) token if you only want to look.

**Music (desktop app only):** when something on this computer is playing through the standard
Linux media controls (Plexamp, a YouTube tab, most players), a small bar appears under the window
with the song, play and pause, skip and seek. `Ctrl+M` hides it, `F11` fills the screen. It is a
remote only: no library and no play history.

**On a phone:** run `hihi-window phone` once. It needs Tailscale on this computer and the
phone, turns on a private https address, and shows a QR code. In Chrome, Add to Home screen
keeps it as an app. Later phones: the window's Phone button.

**Inviting a friend to a room:** Invite, on a room you made, first asks how they reach this Loyd.
A room link is this machine's Tailscale address, so a friend with a Tailscale of their own (or none
yet) can't open it until this machine is shared with their account. Sharing adds one machine to the
Tailscale they already have: they stay signed in to their own. The invite then has two steps, the
Tailscale one first.

Loyd can make that Tailscale link himself, one per invite, used once. Set it up once from the invite
("set that up once"): in Tailscale's admin page, Settings, Trust credentials, add an OAuth credential
with two scopes, Devices Core (Read) and Device Invites (Write), and paste its secret. If Tailscale
won't let that credential share a machine, an API access token (Settings, Keys) works too; it can do
everything in your Tailscale and runs out after at most 90 days. The key stays in
`data/gui-tailscale.json`, readable only by you, and goes only to Tailscale. Invite then shows when
the friend has accepted. Without a key, paste a share link you made in Tailscale (Machines, this
machine, Share).

Sharing a machine lets the friend reach it over Tailscale, and **with Tailscale's default access
rules that is every port on it, not only Loyd.** Invite shows the rule that narrows it
("How to narrow it"). Loyd never changes Tailscale's rules himself.

What it will and won't do: anything that changes a machine is shown first and waits for your
yes. On other machines Loyd himself can only look. The shell acts where Loyd's tools act:
inside his container, unless `LOYD_REMOTE` points him at a machine. Each command runs on its
own, so full-screen programs (vim, top) don't work. Loyd in the window is always the local
model, never the cloud. If Hi Hi shows no projects, `LOYD_BRAIN_CMD` isn't set: joining the
hive as a worker does not share them.

**When Loyd fumbles:** if this computer has Claude Code or OpenCode, buttons under his answer
hand the question to one of them, with what he already tried; `/claude` and `/opencode` do the
same. Nothing goes to the cloud until you press. Neither can run or change anything. Claude
can read files in one folder (`~/Documents`, or `HIHI_HELPERS_DIR`); OpenCode opens no files
and answers from your question and project notes. Claude
Code uses your claude.ai plan, OpenCode its free models, OpenCode Go or Ollama; API keys are
never used. Settings go in `~/.local/share/hihi/helpers.env`; `hihi-helpers check` (in
`deploy/desktop/`) says what it found. Free OpenCode models may keep what you send them.

**Try 3 ways:** set `HIHI_OPENCODE_THREE` in `helpers.env` to three models, for example
`opencode-go/glm-5.3|ollama/qwen3.5:4b,opencode-go/kimi-k3,opencode-go/deepseek-v4-pro` (`a|b`: b
answers when a can't). A button and `/three` ask all three at once. None is told what the others
said; Loyd picks one and every try is shown. Use OpenCode Go or Ollama models here: OpenCode's free
ones refuse a request without tools. With `LOYD_AUTO_HELP=three` in `.env`, Loyd does this by
himself when he ends without an answer, at most 12 times an hour. Then only your question and his
own try are sent: no project notes, no earlier chat.

**Playing Lysergic:** with the Lysergic synth on this computer, put `LOYD_SYNTH=on` in `.env`,
run `docker compose up -d`, and open the window from Hi Hi. Then ask Loyd for a sound: "darker",
"slower, more delay", "a new hard pattern", "load Chrome Squelch", "play it". It works while
Lysergic is open with its MCP server on (its MCP tab, which also decides what is allowed). Each
change keeps a restore point, so "undo that" goes back to just before it, including anything you
turned by hand since; Lysergic's own Undo brings that back. Saving a preset asks you first and never
overwrites. The synth's token stays on the computer: `deploy/desktop/hihi-synth` reads it and
passes on only these few actions (`hihi-synth check` says if it works).

## Let someone audit him

Make a read-only copy of the projects you choose and send them the file. It opens in any
browser. They never connect to this box, so they use none of its model, shell or disk, and
they can change nothing. In the Loyd app pick `a`. By hand, in this folder:

```bash
docker compose exec -T loyd python share.py --list
docker compose exec -T loyd python share.py --projects 2,5 --activity > audit.html
```

`--activity` adds the last 30 days of tool calls (all projects, since the log isn't split
by project); add `--details` for the commands and arguments too. Text that looks like a
secret is removed, but that is a safety net: read the file before you send it. The SHA-256
printed at the end lets them check it arrived unchanged.

It is a copy from one moment, chosen by you. It shows what your records say, not proof that
nothing was left out or edited. A box that shares Hi Hi's memory has nothing of its own to
copy beyond `data/brain.db`.

A read-only (`r`) token is a live login instead: it uses this box and can read what his
container can. It can't read his secrets (see "Secrets stay out of a viewer's reach" in
`MCP.md`), but for someone else the file above is still the better way.

## Connect a client

- **opencode, VS Code, Claude Code, Claude Desktop**: add a remote MCP server at
  `http://127.0.0.1:8848/mcp/` with the header `Authorization: Bearer <token>`.
  `grep LOYD_MCP_TOKENS .env` shows the token (the part after `owner:o:`).
- **From another machine**: set `LOYD_BIND=0.0.0.0` in `.env` and `docker compose up -d`,
  ideally only on Tailscale. The token is the key: keep it in a password manager.
- **claude.ai and the Claude apps**: they need a public https address. Use
  `tailscale funnel --bg 8848`, put that address in `LOYD_MCP_PUBLIC_URL`, then add a
  custom connector at `https://<address>/mcp/` and paste the token on Loyd's sign-in page.

## Choose the model

- **Another Ollama model**: change `OLLAMA_AI_MODEL` in `.env`, then `docker compose up -d`.
  Bigger models answer better and need more memory; measure first with
  `scripts/eval_tools.py` (see `kb/tuning.md`).
- **Your own model server** (llama.cpp's `llama-server`, vLLM, LM Studio, Basalt): set
  `COMPOSE_PROFILES=` (empty, so the bundled Ollama stays off), `LOYD_LLM_API=openai`,
  `OLLAMA_URL=http://<host>:<port>` and `OLLAMA_AI_MODEL=<its model name>`.
- `LOYD_LLM_THINK=off` (the default here) asks thinking models to answer straight away,
  which is several times faster on a CPU.
- `LOYD_NUM_CTX` is the context window, 16384 here. Tools that can't work from his
  container stay off his menu (`LOYD_HIDE_MISSING=on`) unless `LOYD_REMOTE` points him at a
  machine: docker and tmux, and the ones that would describe the container instead of your
  machine (its addresses, neighbors, open ports). Ping, trace, DNS, web and certificate checks
  work out of the box.
- How fast: on 8 CPU cores (Tokyo7, 2026-12-21) `qwen3.5:4b` took 1.5 to 2 minutes per
  question, each one using two to four tools, and got all four test questions right
  (projects, disk, saving a memory, recalling it). A GPU is many times faster. Through MCP
  your Claude or opencode does the thinking, so memory and tools answer at once either way.

## Let Loyd look at this machine

Out of the box Loyd acts inside his own container, so "how full is the disk" answers for
the container. To have him check the machine itself (disk, containers, logs), give him one
SSH key that only works here, as in `deploy/box/README.md` step 2: put the key and a
`config` in `ssh/`, add the public key to root's `authorized_keys`, then set
`LOYD_REMOTE=root@host.docker.internal` in `.env` and `docker compose up -d`.

With that key he changes things on the machine itself, as root, so read the next part first.

## What Loyd may do

Since 2027-01-02 a Loyd of your own starts with the limits off, so you can see what he can
do before deciding what he shouldn't:

- **On his own computer** he runs commands, writes files and changes, archives or deletes
  projects and tasks in his memory without asking. Out of the box "his own computer" is his
  container: read-only but for `data/` and `/tmp`, with no extra rights. With `LOYD_REMOTE`
  set it is the machine you pointed him at.
- **On another machine** you connected in the window (Connect a machine) he gets its whole
  tool menu, shell included. The tools that only look run freely; before any command or
  change there he shows it to you and waits for a yes.
- **Records** (tasks, notes, memories, handoffs), here, in Hi Hi or on another Loyd, don't
  ask: that is what they are for. Renaming, archiving or removing one on another Loyd does.
- **Only what you named.** Before a rename, archive or delete in his own memory, code checks
  the item he picked against your words. If you named something else, nothing happens and he is
  told which one you meant. If your words don't settle it ("delete it", or a name that isn't
  there), you see the item's real name and a yes or no.

What stays, whatever you set, so he can't run away with it: 8 steps to a question, a
repeated call ends the turn, model and command timeouts, 8 commands at once, the commands he
never runs (disk wipe, deleting a system folder, power-off), and a copy of his memory kept
before anything is removed from it (Memory, then Restore, brings it back). One thing still
asks on his own computer: wiping your phone and health numbers, because nothing brings them
back.

A read-only sign-in (an `r` token) is another person, and is as limited as before: no
changes, no removals, no shell on other machines.

To put the limits back, in `.env`, then `docker compose up -d`:

| Setting | What it does |
|---|---|
| `LOYD_ASK=changes` | he asks before every change, and only looks at other machines (as before 2027-01-02) |
| `LOYD_ASK=never` | he never asks, not even on other machines |
| `LOYD_MODE=readonly` | his shell refuses anything that changes the machine |

## Sort Downloads and Desktop (desktop app only)

`hihi-tidy` lists which loose files it would move into `Downloads/Sorted/<kind>/` and
`Desktop/Sorted/<kind>/`, and changes nothing. `hihi-tidy apply` moves what was listed after
you say yes; `hihi-tidy undo` puts them back. It never deletes, overwrites a file,
and leaves folders, links, hidden files, launchers, Ableton sets and the audio beside them,
project and Syncthing folders, files an app launcher runs, anything that looks like a key, and anything changed in the
last day. It sorts by fixed rules; `hihi-tidy suggest` also asks Loyd's local model, by
name only, about the few files the rules don't know, and marks those as his guesses. It runs on your desktop, not in
Loyd's container.

## Join the Hi Hi hive (optional)

In the hive, Hi Hi can send this Loyd work, from the Hi Hi website on your phone too, and
the box shows up among Hi Hi's machines. He keeps his own memory and his own model.

1. In Hi Hi, add this machine as a worker. Hi Hi shows a config block once. Hi Hi's own
   machines: Workers, add a machine (any work, Loyd's chats too). A friend's machine: Your
   access, Lend my GPU (only the shared work of the project it is lent to).
2. In the Loyd app pick **Join the Hi Hi hive** and give it `WORKER_NAME` and
   `HIHI_WORKER_KEY` from that block. Without the app, put these in `.env` and run
   `docker compose up -d`:
   ```
   LOYD_HIVE_URL=https://hihilabs.xyz/workers
   LOYD_HIVE_NAME=<WORKER_NAME>
   LOYD_HIVE_KEY=<HIHI_WORKER_KEY>
   COMPOSE_PROFILES=ollama,hive
   ```
3. `docker compose logs hive` says "checked in with Hi Hi".

The `hive` container speaks the same worker protocol as Hi Hi's GPU workers and takes only
`ai_task` jobs: a chat round (Hi Hi runs the tools, this box's model answers) or a one-shot
question (Loyd answers with his own tools, read-only). It never takes update or restart
commands from Hi Hi; you update the box yourself. To leave, pick **Leave the Hi Hi hive**,
and press Stop lending in Hi Hi so the key stops working.

**Sharing memory with Hi Hi** is a separate step: with a brain key from a Hi Hi admin in
`ssh/hihilabs_brain`, set `LOYD_BRAIN_CMD` (the line is in `env.example`). Loyd then uses
Hi Hi's project memory instead of `data/brain.db`, even when Hi Hi is unreachable, so he
never keeps two memories. `docker compose exec loyd python localbrain.py export >
data/export.json` writes what he learned on his own as JSON.

## Your memory is safe across updates

Everything he knows is `data/brain.db`. The file carries a version number, and a newer Loyd
moves it on one step at a time, each step all or nothing. Before any step, and before every
update from the Loyd menu, a checked copy goes to `data/backups/` (the newest 10 of each kind
are kept). If an update ever fails half way, the file is as it was and the copy is there too.
A file made by a newer Loyd is never touched by an older one: he says so instead.

In the Loyd window, **Memory** (operators only) shows what is in it and the backups, and has
two buttons. **Export** downloads a checked copy: keep one on another device, because
`data/backups` is on the same disk. **Restore** puts back a backup from the list or a file
you choose (from an export, or another computer). The file is checked first, and what is
there now is backed up, so a restore can be undone the same way.

By hand:

```
docker compose exec loyd python localbrain.py backup          # a copy in data/backups now
docker compose exec loyd python localbrain.py backups         # the copies, newest first
docker compose exec loyd python localbrain.py restore <name>  # a name from that list, or /root/.loyd/<file> for a file in data/
docker compose exec loyd python localbrain.py version         # the file's version, and this Loyd's
```

With Loyd stopped, `docker compose run --rm --no-deps loyd python localbrain.py backup` does
the same.

## Day to day

- Stop: `docker compose down`. Update: `git pull && docker compose up -d --build` (the Loyd
  menu's Update backs up his memory first; by hand, run the backup line below before `git pull`).
- Back up: copy `data/`. That is everything he knows.
- Start his memory over: stop, move `data/brain.db` away, start. `LOYD_BRAIN_SEED=off`
  in `.env` skips the sample project.
- Cut all access: change the token in `.env`, then `docker compose up -d`.
