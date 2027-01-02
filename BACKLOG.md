# Loyd backlog

Worked by the **"Loyd backlog"** scheduled task (every 5 hours) and by humans.
Rules for the agent: take the **first unchecked item in "Agent-ready"**, do only
that item, add tests, keep CI green, open a PR that also ticks the box here.
Never deploy, merge, rotate tokens, or touch hosts — those are in "Needs a human".
If an item turns out bigger than one PR, split it here and do the first piece.

## Agent-ready (top = next)

- [ ] **DSPy prototype: auto-router classifier** (see `kb/dspy.md`): `scripts/dspy_router.py`
      runs a DSPy version of `brain.py`'s YES/NO router on exported rated traces and reports its
      accuracy next to the current prompt. Optional deps in `requirements-dspy.txt`; local models
      only; tests must not need DSPy installed. Needs enough rated traces first.
- [ ] **Two-part asks: don't stop after the first part** (seen on `hard-step-04`, about one run
      in three on qwen4): asked "check X; if it isn't Y, find out Z", the model sometimes answers
      after X alone. Try one line in `build_system` ("if the request has a second part that depends
      on the first result, do it before answering"), then score the hard set through `--loop`,
      at least four passes before and after. Add two more two-part cases to `evals/hard.jsonl` first.

## Notes, later (binsky picks the order; not for the backlog task)

First version (2027-01-02, `notes.py`, `gui/notes.js`): notes in a project or in none (only you),
tags, pins, search, trash, tickable checklists, [[links]] with "Linked from", Share to a room,
Notes button on phone and desktop, Notes tab (Ctrl+4) in the Loyd window. Notesnook is GPL-3.0,
so none of its code is used here; only the ideas. Later, roughly in this order:

- [ ] Quick capture on the phone: a "New note" long-press shortcut and "Save as a note" in the
      share sheet (native app change, next free app version).
- [ ] A locked note: sealed on the device with its own passphrase (like Notesnook's vault), so even
      Loyd and this box can't read it. Reuse the rooms crypto (gui/locked.js).
- [ ] Colours on notes, nested notebooks (sub-projects), and sort by title or date.
- [ ] Note history: keep the last few versions and put one back.
- [ ] Reminders on a note, through reminders.py (the phone already rings them).
- [ ] Pictures and files in a note, sealed pieces like room files.
- [ ] "Ask Loyd about this note", and let Loyd write a note (MCP tool) into a project notebook.
- [ ] A note that stays in step with its room copy, instead of one copy at a time.
- [ ] The trash empties itself after 30 days; import from Notesnook, Keep or Markdown files;
      Export as Markdown.

## Needs a human

- [ ] camagent: decide on agreement-gated auto-accept (both models agree → accept, else review) and Qwen + valid-list snap for refrigerant (36% → 86%). See `kb/vision-accuracy.md`.
- [ ] Fix the golden labels from `golden_second_check_20260922.md` (a person confirms each), then re-run `scripts/vision_eval.py`.
- [ ] Optional: switch panel to the hardened `deploy/loyd-mcp.service` (review the paths first), then redeploy with `deploy/deploy.sh`.
- [ ] For field audits: install nmap on the field device (laptop / Termux: `pkg install nmap dnsutils openssl-tool`), write the scope file from the client's written authorization, then `LOYD_KITS=...,audit`.
- [ ] Install mosh on Tokyo7 (Unraid: un-get / NerdTools) so `mosh tokyo7 -- tmux new -A -s loyd loyd` works from the phone; Termux + Tailscale on the Samsung.
- [ ] Switch on the new kits' write commands after one supervised run each against the real system, then flip
      `"verified": true`: `forge_merge`, `forge_tag`, `forge_sync` (`kits/forge.json`; tested so far only against the
      stand-in Forge in `tests/test_forge_kit.py`) and `server_restart_service` (`kits/server.json`).
- [ ] Score the 4B model with `forge`, `server` and `resources` loaded (`scripts/eval_tools.py`, 56 new cases) before
      adding any of them to `profiles/standalone.json`; the last score was taken at 30 tools.
- [ ] Verify the `hihilabs` kit commands (`kits/hihilabs.json`: container name, test runner, migrate) and set `LOYD_KITS=ops,hihilabs` on the MCP server against the real container/repo and flip
      `"verified": true` (first app-dev kit, chosen 2026-11-18).
- [ ] Decide if/when to flip `LOYD_BRAIN_POLICY` to `auto` (reverses "GPU box never primary").
- [ ] GPU plan (decided 2026-11-18: Quadros are out; the two 5060 Tis time-share). Confirm
      what the vision pipeline needs offline (does anything run without CompanyCam?) and
      pick the 32B offline model that fits both cards with useful context.
- [ ] LoRA experiment (after traces + a 30–50 task eval set exist): base Qwen + per-kit
      adapters trained only on `trainable` data; keep only if it beats the base on the eval.
- [ ] Merge PR #1, then on panel: `git -C /opt/loyd checkout main && git -C /opt/loyd pull`.
- [ ] Rotate the `admin1` token (it was shown in a chat on 2026-11-18). Reconnect clients after.
- [ ] Create the `loyd-ro` login on Tokyo7 and set `LOYD_REMOTE_READONLY` (MCP.md).
- [ ] Per-person tokens for Geoff and IamMe (read-only to start).
- [ ] Update the Tokyo7 CLI checkout (`/mnt/user/appdata/loyd`) after merge.

## Done

- [x] Guard: a tool call missing required arguments never runs (`tools.execute_tool`; one reply for every tool and caller, naming all of them) — tests/test_missing_args.py. Measured on qwen4: it never makes such a call, so no score change; the failure first blamed on this was the model stopping after step 1 (`kb/tuning.md` "Missing-arguments guard").
- [x] Wording fixes, measured: DNS `type`, triage `service`, container-logs hint, and "answer once the output shows the cause" in the system prompt. On qwen4 the strict answer score went 8/11 to 11/11 (twice), nothing dropped; the container-logs hint is unproven — `kb/tuning.md` "Wording fixes, measured"
- [x] Eval through the real loop: `scripts/eval_tools.py --loop` plays each case through `loyd_core.LoydAgent` with canned results as the executor, so the repeat guard and step limit count; extra calls are counted, not fatal — tests/test_eval_tools.py. First real numbers (qwen4 on Basalt: strict 8/11 answers, loop 11/11) are in `kb/tuning.md`.
- [x] Harder eval + docs: `evals/hard.jsonl` (22 cases: no-tool, ambiguous/negated, multi-step with canned output; new "answer" score), six models scored in `kb/tuning.md` (tuning ladder, findings), `MAP.md` quick-glance page with a test that keeps it current — tests/test_eval_tools.py, tests/test_docs.py
- [x] Pocket Loyd 3/n: no-model mode — `loyd --no-model` (or `LOYD_NO_MODEL=1`): a numbered tool menu; a number, name or fragment runs a tool (asks for its parameters, or take `name=value`), any other text searches the notes; `/menu` and `/run` do the same inside a normal session. Same executor, y/N gate and audit log; no model is contacted — `nomodel.py`, tests/test_nomodel.py
- [x] Pocket Loyd 2/n: profiles — `LOYD_PROFILE` loads `profiles/<name>.json` as env defaults (`profiles.py`; hand-set variables win), `LOYD_TOOLS` / `LOYD_MAX_TOOLS` trim and cap the tool menu (off-menu tools are refused), new `local-only` brain policy, shipped `pocket` profile — tests/test_profiles.py. First eval scores recorded in `kb/pocket-loyd.md`.
- [x] Pocket Loyd 1/n: tool-choice eval — `evals/<kit>.jsonl` (task, expected tool, must-have args, accepted alternatives) and `scripts/eval_tools.py --model M` (one question per task, scores tool and tool+args per kit, runs no tools; `--no-core`, `--max-tools`, `--json`); first sets: `ops` (16), `netdiag` (18) — tests/test_eval_tools.py. Not yet run against a real model.
- [x] Tests for `cli.py`: `should_confirm` (write tools, destructive shell only in operator mode), `/tools` `/model` `/audit` `/help` and usage lines, `self_update` refusing a detached HEAD without pulling — tests/test_cli.py (gpu_mode confirm rule and `/good` `/bad` were already covered)
- [x] Tests for `loyd_core`: `_first_json_obj`, `_extract_call` (native, string args, text-JSON shapes, none), confirm and decline paths, text-JSON observations — tests/test_loyd_core.py (conclude-guard already covered by test_brain.py `test_outcome_step_limit`)
- [x] Small-model double tool call: a repeated or near-identical call (`loyd_core._call_key`: whitespace, "50" vs 50, empty args) is served from cache and the next step gets no tools, so the model must answer; still calling a tool as text after that is not "final", so the router escalates — tests/test_repeat_guard.py
- [x] hihilabs brain tools on the connector (`hihibrain.py`, `LOYD_BRAIN_CMD`): the nine brain tools passed through hihilabs' own door, so claude.ai sessions can read briefs and leave memories and handoffs — tests; **needs on panel:** pull to main, add `LOYD_BRAIN_CMD` to `/etc/loyd/tokyo7.env`, restart `loyd-mcp-tokyo7`
- [x] GPU modes 3/3: CLI suggests `/gpu offline` when Claude is unreachable (and `/gpu online` when it is back) once per change, only if `gpu_mode` is configured; `/gpu` = dry run then y/N; never auto-flips — tests/test_gpu_offline_hook.py
- [x] GPU modes 2/3: operator-only `gpu_mode` tool (`gpumode.py`; dry run first, apply only after y/N and a passing dry run; on with `LOYD_GPU_MODE_CONFIG`) + local brain sends the recorded `keep_alive` in `online` (`LOYD_GPU_MODE_STATE`) — tests/test_gpumode_tool.py
- [x] GPU modes 1/3: `scripts/gpu_mode.sh online|offline|status [--apply]` (dry-run default, config file `deploy/gpu-mode.env.example`, offline only when vision is idle or in the night window, never pauses vision) — tests/test_gpu_mode.py
- [x] Vision accuracy measured (`scripts/vision_eval.py`, `kb/vision-accuracy.md`): agreement-gated auto-accept and Qwen+snap for refrigerant are the big wins — 2026-11-19
- [x] Brain router: `brain.py` + `LOYD_BRAIN_POLICY=claude-first|local-first|auto` (default claude-first; auto asks local one YES/NO, doubt → Claude; local-first escalates on error/empty/step limit via `LoydAgent.last_outcome`) — tests/test_brain.py
- [x] `audit_tail` (operator-only, filter by actor/outcome) and per-identity MCP rate limit (`LOYD_MCP_RATE`, default 60/min, throttles audited) — PR #1
- [x] Trace recorder: `loydtrace.py` (`LOYD_TRACE_DIR`), `/good` `/bad` ratings in the CLI, `scripts/export_training.py` (local + rated-good only; Claude traces refused twice, incl. a tampered-file test) — PR #1
- [x] Safe deploy codified: `deploy/deploy.sh <ref> [--dry-run]` (worktree, tests, spare-port smoke, scheduled restart + auto-rollback), tested end to end with a real smoke server and a forced rollback; hardened `deploy/loyd-mcp.service` example — PR #1
- [x] Knowledge base: `kb.py` (`search_kb`, `read_kb`; BM25 over sections of kb/*.md + repo docs, stdlib, offline), seeded with the Tokyo7 stack map and outage/deploy runbooks — PR #1
- [x] `tail_logs` — covered by the `ops` kit's `ops_container_logs` (name + last N lines) — PR #1
- [x] `audit` kit (`auditkit.py`): scope-file gate, discover/services (nmap, rate-limited), TLS, mail DNS, report; real-nmap test — PR #1
- [x] Offline detection: one cached probe of the Claude API (120 s), mid-request network errors remembered, `LOYD_OFFLINE=1/0`, OFFLINE banner — PR #1
- [x] tmux tools: `run_in_tmux` (Loyd's own `tmux -L loyd` server, run_shell's rules), `job_output`, `tmux_read` — live-tested on Tokyo7 — PR #1
- [x] `netdiag` kit (11 read-only commands incl. layered `triage`), all run live on Tokyo7 2026-11-18 — PR #1
- [x] Kit framework: `kits.py`, `kits/ops.json` (verified, read-only), `kits/hihilabs.json` skeleton (unverified) — PR #1
- [x] OAuth completed (signed short-lived tokens, refresh, redirect validation) — PR #1
- [x] Read-only callers get a read-only shell; `LOYD_REMOTE_READONLY` — PR #1
- [x] Audit log (+ rotation), remote `write_file`, head+tail trimming, CI — PR #1
- [x] Claude backend → `claude-opus-5-5`, prompt caching, effort, refusal fallbacks — PR #1
- [x] Deployed to panel 2026-11-18 (e7c9f73), health-checked with auto-rollback armed
