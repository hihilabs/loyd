# Hosted copies

A private Loyd window for one person who has no server of their own. Each copy has its
own container, data folder and sign-in. All copies share one local model server.

**Not ready for the public.** Nothing here has been started on our hardware yet.

## Start one

First put the firewall rule in place (once, as root, and again after a reboot):

```bash
./firewall.sh on                 # model server on this host, port 11434
./firewall.sh on 192.168.0.5 11434   # or one somewhere else
```

It lets a copy reach the model server and the public internet (that is Hi Hi) and nothing
else: not this host, not the home network, not Tailscale, not another copy. `new.sh`
starts nothing while the rule is missing.
For the same reason a copy does not come back by itself after a reboot: run `./firewall.sh on`,
then `./new.sh` again.

```bash
MODEL_URL=http://host.docker.internal:11434 ./new.sh alex 8901
```

It prints a one-time sign-in code. The copy listens on `127.0.0.1:8901` only. Put an https
address in front of it (a reverse proxy that sends `X-Forwarded-Proto`) before anyone else
can use it.

## What a copy can and cannot do

`LOYD_HOSTED=on` removes every tool except the copy's own projects, tasks, notes and memory:
no shell, no files, no containers, no network checks, no connecting to other machines. The
one place it will call is Hi Hi, with a project key the person pastes.
The one other: Tailscale's API, and only when the copy's owner pastes a Tailscale key so room invites
can share the machine the copy is on (`tailshare.py`). A key whose Tailscale doesn't have that machine is refused.

## Limits

Each copy may keep 100 MB of memory (`COPY_MAX_MB` in its env file), 10 MB of audit log, and
ask the model 30 questions an hour (`COPY_CHATS_PER_HOUR`).

## Still to do before strangers

- An https proxy in front, and a yes to run this on our hardware.
- A try with the real model and more than one copy at once.

## Stop, back up, move

- Stop: `docker compose -p hihi-alex --env-file people/alex/env down`
- Back up or hand over: copy `people/alex/data/`. That is everything in their copy, and a
  standalone install reads the same files.
