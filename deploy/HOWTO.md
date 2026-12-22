# How to: a Loyd of your own

Loyd is Hi Hi's assistant. This puts a Loyd on your own computer: his own memory, his own
local model, a menu to talk to him, and the option to join the Hi Hi hive. No Hi Hi
account, cloud model or API key is needed to start.

## What you need

- **Linux** (Ubuntu desktop, any Linux box, a Proxmox VM) or **Windows 10/11**.
- **Docker**: Docker Engine on Linux, Docker Desktop on Windows. The Hi Hi app offers to
  install it.
- **An NVIDIA GPU is optional.** With one, answers take seconds; on a CPU they take a minute
  or two. The model is about 3 GB.

## Install

### Ubuntu desktop

```bash
curl -fsSL https://raw.githubusercontent.com/hihilabs/loyd/main/deploy/desktop/install.sh | bash
```

Then click **Hi Hi** in the app grid.

### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/hihilabs/loyd/main/deploy/windows/install.ps1 | iex
```

Then click **Hi Hi** in the Start Menu or on the Desktop.

### A server or Proxmox VM (no desktop)

```bash
git clone https://github.com/hihilabs/loyd.git
cd loyd/deploy/standalone && ./up.sh
```

Then `docker compose exec loyd loyd` to talk to him.

> While this is still being tested, the code lives on the `loyd-standalone` branch: put
> `HIHI_BRANCH=loyd-standalone` before `bash` (Ubuntu), run
> `$env:HIHI_BRANCH='loyd-standalone'` first (Windows), or `git clone -b loyd-standalone`,
> and use `loyd-standalone` in place of `main` in the addresses above.

## The first click

Hi Hi checks Docker (and the NVIDIA container toolkit on Linux, when there is a GPU),
asks before anything that needs admin rights, makes Loyd his own private token, picks a
free port, starts him and downloads his model. After that, every click opens the menu.

## The menu

| Pick | What it does |
|---|---|
| 1 Talk to Loyd | a chat in the terminal |
| 2 Ask Loyd one thing | one question, one answer |
| 3 How to connect | the address and where your token is, for opencode, VS Code, Claude Code or Claude Desktop |
| 4 Update Loyd | gets the newest Loyd and restarts him; his memory stays |
| 5 Watch the logs | what Loyd and his model are doing |
| 6 Stop / 7 Start | stop him or start him again |
| 8 Join / Leave the Hi Hi hive | see below |

## Connect your Claude or opencode

Add a remote MCP server at `http://127.0.0.1:8848/mcp/` with the header
`Authorization: Bearer <your token>`. Menu pick 3 shows the address and where the token is.
Keep the token like a password.

## Join the Hi Hi hive

In the hive, Hi Hi can send this Loyd work (from your phone too), and the machine shows up
among Hi Hi's machines. He keeps his own memory and model.

1. In Hi Hi, add the machine as a worker. Hi Hi shows a config block once.
   - **Hi Hi's own machines:** Workers, add a machine. It can take any work, Loyd's chats too.
   - **A friend's machine:** Your access, Lend my GPU. It takes only the shared work of the
     project it is lent to, never private work or Loyd's own chats.
2. In the Hi Hi app, pick 8 and give it `WORKER_NAME` and `HIHI_WORKER_KEY` from that block.
3. The menu then says "In the Hi Hi hive as <name>".

To leave, pick 8 again, and press Stop lending in Hi Hi so the key stops working.

## Where things are

| | Linux | Windows |
|---|---|---|
| Loyd | `~/.local/share/hihi/loyd` | `%LOCALAPPDATA%\HiHi\loyd` |
| His memory | `deploy/standalone/data/brain.db` | same, under the folder above |
| Settings and token | `deploy/standalone/.env` | same |

Back up `data` to keep everything he knows. More detail: `deploy/standalone/README.md`.

## If something goes wrong

- **The menu takes a while:** the first look at Docker can take a few seconds; the logo
  glows while it waits.
- **"Model is still downloading":** chat works once it finishes (pick 5 to watch).
- **No GPU used on Linux:** run Hi Hi again and accept the NVIDIA container toolkit.
- **Windows says Docker Desktop is not running:** open Docker Desktop, wait until it says
  running, then click Hi Hi again.
