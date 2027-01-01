# How to: a Loyd of your own

Loyd is what runs on your own devices. This puts a Loyd on your own computer: his own memory, his own
local model, a menu to talk to him, and the option to join the Hi Hi hive. No Hi Hi
account, cloud model or API key is needed to start.

## What you need

- **Linux** (Ubuntu desktop, any Linux box, a Proxmox VM) or **Windows 10/11**.
- **Docker**: Docker Engine on Linux, Docker Desktop on Windows. The Loyd app offers to
  install it.
- **A graphics card is optional:** NVIDIA, AMD Radeon or Intel Arc. With one, answers take
  seconds; on a CPU they take a minute or two. The model is about 3 GB.
  - Linux: NVIDIA needs NVIDIA's container toolkit (the app offers it). AMD and Intel Arc need
    nothing extra; AMD's ROCm driver makes newer Radeons faster.
  - Windows: NVIDIA runs inside Docker. AMD and Intel Arc run through Ollama for Windows
    (the app offers to install it), because Docker Desktop only lends out NVIDIA cards.

## Install

### Ubuntu desktop

```bash
curl -fsSL https://raw.githubusercontent.com/hihilabs/loyd/main/deploy/desktop/install.sh | bash
```

Then click **Loyd** in the app grid.

### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/hihilabs/loyd/main/deploy/windows/install.ps1 | iex
```

Then click **Loyd** in the Start Menu or on the Desktop.

### A server or Proxmox VM (no desktop)

```bash
git clone https://github.com/hihilabs/loyd.git
cd loyd/deploy/standalone && ./up.sh
```

Then `docker compose exec loyd loyd` to talk to him.

> Loyd installs the newest Loyd release (a tag such as `v0.1.0`), and **Update** moves it to
> the next release once there is one. To follow `main` instead, with every change as it lands,
> put `HIHI_BRANCH=main` before `bash` (Ubuntu), run `$env:HIHI_BRANCH='main'` first (Windows),
> or `git clone` without `-b`. A copy installed before releases existed stays on `main`.

## The first click

Loyd checks Docker (and NVIDIA's container toolkit on Linux, for an NVIDIA card), finds
your graphics card,
asks before anything that needs admin rights, makes Loyd his own private token, picks a
free port, starts him and downloads his model. After that, every click opens the menu.

## The menu

| Pick | What it does |
|---|---|
| w Open the Loyd window | your projects, a terminal and Loyd in one window (below) |
| p Put the window on your phone | turns on a private address and shows a code to scan |
| 1 Talk to Loyd | a chat in the terminal |
| 2 Ask Loyd one thing | one question, one answer |
| 3 How to connect | the address and where your token is, for opencode, VS Code, Claude Code or Claude Desktop |
| 4 Update Loyd | gets the newest Loyd and restarts him; his memory stays |
| 5 Watch the logs | what Loyd and his model are doing |
| 6 Stop / 7 Start | stop him or start him again |
| 8 Join / Leave the Hi Hi hive | see below |
| a Make a read-only copy | one file of the projects you pick, for someone else to audit; they never connect to your machine |

## The window (and your phone)

`w` in the Loyd menu, or **Loyd Window** in the app grid, opens your projects, a terminal and Loyd in one window. On an
Ubuntu desktop it is an app of its own and needs no browser. F11 fills
the screen. When music is playing on the computer, the app shows a small bar to pause, skip
and seek it. To
have the same on your phone, pick `p` (or run `hihi-window phone`) and point the phone's camera at the
code. It uses Tailscale, so only your own devices can reach it.

On Windows, or a server with no desktop, run this in `deploy/standalone`, then open
`http://127.0.0.1:8849/` and type the code it prints:

```
docker compose exec gui python gui.py code
```

More: `deploy/standalone/README.md`, "The window".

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
2. In the Loyd app, pick 8 and give it `WORKER_NAME` and `HIHI_WORKER_KEY` from that block.
3. The menu then says "In the Hi Hi hive as <name>".

To leave, pick 8 again, and press Stop lending in Hi Hi so the key stops working.

## Where things are

| | Linux | Windows |
|---|---|---|
| Loyd | `~/.local/share/hihi/loyd` | `%LOCALAPPDATA%\HiHi\loyd` |
| His memory | `deploy/standalone/data/brain.db` | same, under the folder above |
| Settings and token | `deploy/standalone/.env` | same |

His memory is backed up to `data/backups` before every update and every change to its shape;
**Memory** in the window exports a copy or restores one. Back up `data` to another device to keep
everything he knows. More detail: `deploy/standalone/README.md`.

## If something goes wrong

- **The menu takes a while:** the first look at Docker can take a few seconds; the logo
  glows while it waits.
- **"Model is still downloading":** chat works once it finishes (pick 5 to watch).
- **NVIDIA card not used on Linux:** install NVIDIA's container toolkit (the first run
  offers it), then pick 4 (Update): Loyd offers to switch to the card.
- **Installed AMD's ROCm driver later:** pick 4 (Update): Loyd offers to switch from Vulkan
  to ROCm.
- **Windows, AMD or Intel card, "Loyd can't reach Ollama for Windows":** set the Windows
  environment variable `OLLAMA_HOST` to `0.0.0.0`, quit Ollama from the tray and open it
  again. Ollama can then be reached from other computers on your network too, so allow it
  on private networks only when Windows asks.
- **Windows, AMD or Intel card, "Ollama for Windows isn't running":** open Ollama from the
  Start Menu.
- **Windows says Docker Desktop is not running:** open Docker Desktop, wait until it says
  running, then click Loyd again.
