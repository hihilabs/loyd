# Hosted copies

A private copy of Hi Hi for one person who has no server of their own. Each copy has its
own container, data folder and sign-in. All copies share one local model server.

**Not ready for the public.** Nothing here has been started on our hardware yet.

## Start one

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

## Still to do before strangers

- A firewall rule so a copy cannot reach our home network or other services on the host.
  The app has no tool that would, but the container itself still can.
- A limit on how much disk one copy may use.
- A queue or limit on the shared model, so one person cannot hold it.

## Stop, back up, move

- Stop: `docker compose -p hihi-alex --env-file people/alex/env down`
- Back up or hand over: copy `people/alex/data/`. That is everything in their copy, and a
  standalone install reads the same files.
