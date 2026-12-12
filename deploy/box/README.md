# Loyd on a box of your own (Unraid first)

One Loyd per box. It runs in a container and reaches **its own host** over SSH,
the same way the tokyo7 Loyd reaches tokyo7. The container holds no host access
of its own: everything goes through one SSH key that only works on this box.
Your Claude (website, app, Desktop or Claude Code) talks to it through
**Tailscale Funnel**, so no ports are opened on your router.

Every change it makes is shown to you in Claude for approval first, and written
to an audit log on the box (`data/audit.jsonl`).

## What you need

- Unraid with the **Docker Compose Manager** plugin and the **Tailscale** plugin
  (signed in to your own tailnet).
- About 20 minutes.

## 1. Get the files (2 min)

In the Unraid terminal:

```bash
mkdir -p /boot/config/plugins/compose.manager/projects/LOYD
cd /mnt/user/appdata && git clone -b ccr-2df37df4-nk6ydn https://github.com/hihilabs/loyd.git loyd-src
cd loyd-src/deploy/box
```

## 2. A key that lets Loyd reach this box (2 min)

```bash
mkdir -p ssh data && chmod 700 ssh
ssh-keygen -q -t ed25519 -N '' -C loyd-box -f ssh/loyd_box
cp ssh-config.example ssh/config
cat ssh/loyd_box.pub >> /root/.ssh/authorized_keys
```

Unraid rebuilds `/root/.ssh` at boot from **Users → root → SSH authorized keys**,
so also paste the contents of `ssh/loyd_box.pub` there and click **Apply**, or
Loyd loses access after the next reboot.

## 3. Your token (1 min)

```bash
cp box.env.example box.env && chmod 600 box.env
openssl rand -hex 24      # copy this: it is your Loyd token
```

Open `box.env` and put it in place of `CHANGE_ME` (keep `owner:o:` in front).
This token is the key to your box: keep it in your password manager, never in
chat or email.

## 4. Start it (3 min)

```bash
docker compose up -d --build
curl -s http://127.0.0.1:8848/healthz          # {"ok": true}
```

## 5. Make it reachable for Claude (3 min)

```bash
tailscale funnel --bg 8848
tailscale funnel status          # shows https://<box>.<tailnet>.ts.net
```

Put that address in `box.env` as `LOYD_MCP_PUBLIC_URL`, then
`docker compose up -d` again.

## 6. Connect your Claude (2 min)

On claude.ai: **Settings → Connectors → Add custom connector**, address
`https://<box>.<tailnet>.ts.net/mcp/` (keep the last slash). Claude opens Loyd's sign-in page: paste
your token from step 3 and click **Authorize**. The Claude app on your phone
picks it up from your account.

Try: *"Loyd, how much disk is free and which containers are running?"*

## Turning it off

- Stop it: `docker compose down` in this folder.
- Cut all access at once: `tailscale funnel 8848 off`, or change the token in
  `box.env` and `docker compose up -d` (every connected Claude is signed out).
- Remove its SSH access: delete the `loyd-box` line from root's authorized keys.

## Letting the HiHi team help

Only if you want it: add a second line to `LOYD_MCP_TOKENS`,
`hihi:r:<another token>` (read-only: it can look, never change anything), and
send that token privately. Remove the line to take it back.
