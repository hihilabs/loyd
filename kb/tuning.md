<!-- source: claude -->
# Tuning Loyd's local model (started 2026-12-05)

How we measure the local brain, what the numbers say so far, and the order to improve
it in. The rule throughout: **measure, change one thing, measure again.** Nothing here
changes what Loyd may do; the gates stay the same whatever the model.

## What "better" means
Loyd's local model has three jobs, from easiest to hardest:
1. **Pick the right tool** with the right details for a plain ask.
2. **Know when not to use a tool** (a chat question, a thank-you).
3. **Carry a task through**: call, read the result, call again or answer; then say
   something correct about what it found.

Job 1 is close to solved on today's models (see `kb/pocket-loyd.md`). Jobs 2 and 3 are
where models differ, and that is what `evals/hard.jsonl` measures.

## How to measure
```
python3 scripts/eval_tools.py --model <ollama model>                 # every set
python3 scripts/eval_tools.py --model <m> --sets hard                # the hard set only
python3 scripts/eval_tools.py --model <m> --max-tools 8              # a smaller menu
LOYD_PROFILE=pocket python3 scripts/eval_tools.py --model <m>        # a profile's real menu
python3 scripts/eval_tools.py --model <m> --sets hard --loop         # through Loyd's real loop
```
Two ways to play a case. **Strict** (the default) gives the model one reply per step and
fails the case on the first call that isn't the expected one: it shows how clean a model
is. **`--loop`** plays the case through `loyd_core.LoydAgent` itself, so the repeat guard
and the step limit apply as they do in use: extra calls are counted instead of fatal,
and the answer is whatever the loop ends with. It shows whether Loyd gets there. Run
both and compare: a model that is poor in strict but fine in loop is being rescued by
the guards.

It runs no tools (multi-step tasks get canned results), so it is safe anywhere an ollama
answers. Three scores: **tool** (right call, or correctly none), **tool+args** (and the
right details), **answer** (finished with text that contains the expected facts).

| Set | Tasks | What it asks |
|---|---|---|
| `evals/ops.jsonl` | 16 | one obvious tool per task, `ops` kit |
| `evals/netdiag.jsonl` | 18 | one obvious tool per task, `netdiag` kit |
| `evals/hard.jsonl` | 22 | 6 no-tool, 9 ambiguous or negated, 7 multi-step with canned output |

Adding a case: one JSON line (formats in `scripts/eval_tools.py`); the tests check every
set against the kits. Use generic hosts only (`example.com`, `192.168.1.x`), so sets stay
shareable. When a real answer goes wrong in use, turn it into a case: that is how the
sets get honest.

## Scores on the hard set
First run: Tokyo7, GPU1 ollama, full 28-tool menu, 2026-12-05. 22 tasks; 11 of them
check the final answer.

| model | size on disk | tool | tool+args | answer | time |
|---|---|---|---|---|---|
| gemma4:e4b | 9.6 GB | 22/22 | 19/22 | 10/11 | 128 s |
| gemma4:e2b | 4.6 GB | 21/22 | 19/22 | 10/11 | 124 s* |
| qwen3.5:4b | 3.3 GB | 21/22 | 19/22 | 9/11 | 78 s |
| loyd-agent (qwen3.5:9b) | 6.6 GB | 22/22 | 20/22 | 7/11 | 97 s |
| qwen2.5-coder:7b (the CLI's default local model) | 4.7 GB | 17/22 | 14/22 | 6/11 | 18 s |
| llama3.1:8b | 4.9 GB | 13/22 | 10/22 | 4/11 | 37 s |

\* includes loading the model. Times are for the whole set on a 16 GB GPU, not a phone.

## qwen4 on Basalt, strict and loop (2026-12-31)
Tokyo7's local model is now `qwen4`, served by Basalt over the OpenAI-style API
(`--api openai --url http://127.0.0.1:11436`). Full 28-tool menu, default settings.

| set | mode | tool | tool+args | answer | extra calls | time |
|---|---|---|---|---|---|---|
| ops + netdiag (34) | strict | 33/34 | 33/34 | | | 11 s |
| hard (22) | strict | 22/22 | 19/22 | 8/11 | | 16 s |
| hard (22) | loop | 22/22 | 18/22 | 11/11 | 16 | 39 s |

- **Through the real loop it gets every answer right.** The three strict "answer" misses
  were all one more call before answering (`search_kb`, a second DNS check, a ping). In
  the loop those calls are allowed, and the answers that follow are correct. So the strict
  answer column does understate real use, as suspected on 2026-12-05.
- **It is thorough, not lost.** 16 extra calls over 22 tasks: it double-checks before it
  answers. That costs time (39 s against 16 s), not correctness. The "answer should follow
  once the output names the cause" wording fix is aimed at exactly this.
- **It is fast.** The hard set takes 16 s strict; the best Ollama models on 2026-12-05
  took 78–128 s on the same card. It also knows when not to use a tool (6 of 6).
- **One plain miss:** "why did the container called worker crash? look at its logs" got
  `ops_containers` first (ops-15).
- The tool+args gaps are accepted alternatives (a fair different first tool), not errors.
- Not comparable line for line with the 2026-12-05 table: different server, and the
  OpenAI path sends no fixed temperature. Re-score the older models in loop mode before
  ranking them against this.

## Wording fixes, measured (rung 2, 2026-12-31)
Four small edits, all aimed at misses the models shared: `netdiag_dns_lookup` says when
to pass `type`; `netdiag_triage` says to pass `service` when a site is named;
`ops_container_logs` says to go straight there for a crashed container; and system-prompt
rule 4 says to answer once a tool's output shows the cause instead of double-checking.
Scored on qwen4 (Basalt), same code before and after except the wording.

| measure | before | after |
|---|---|---|
| hard, strict: tool (2 passes) | 21, 22 /22 | 22, 22 /22 |
| hard, strict: tool+args | 17, 18 /22 | 19, 19 /22 |
| hard, strict: answer | **8, 8 /11** | **11, 11 /11** |
| hard, loop: answer (3 passes) | 11, 10, 11 /11 | 11, 10, 11 /11 |
| hard, loop: extra calls in multi-step cases | 4, 3, 3 | 0, 3, 1 |
| easy sets, strict: tool | 33, 32 /34 | 32, 33 /34 |

- **Proven: "answer once you know."** In strict mode the model used to make one more call
  before answering on three tasks; now it answers at once, in both passes. Through the
  loop the answers were already right, and it now wanders a little less (10 extra calls
  before, 4 after, over three passes), though three passes is thin evidence for the size
  of that.
- **No drop anywhere.** The easy sets move between 32 and 33 from run to run before and
  after alike: that is this model's noise (no fixed temperature on the OpenAI path), so
  score any change at least twice.
- **Not proven: the crashed-container wording.** One of the two "look at its logs" tasks
  (ops-15 / ops-16) is still answered with the container list or `get_container_status`
  on every run. Kept because it does no harm; a better fix may be fewer overlapping
  container tools on the menu.
- One multi-step case (hard-step-04, "port closed, then is the host up?") failed once in
  three passes both before and after. (First read as "it called the port tool again with
  no arguments"; that was the report mislabelling it. See the next section.)
- Counting fix found on the way: `--loop` used to keep a one-call case running after the
  right call, and the model then tried other tools; such cases now stop at the first
  call, so "extra calls" means multi-step cases only. (The 16 extra calls in the table
  above were counted the old way.)

## Missing-arguments guard (rung 3, 2026-12-31)
`tools.execute_tool` now refuses, before running anything, a call that leaves out an
argument the tool's schema requires. Every tool and every caller (terminal, MCP server, the hand-driven menu)
gets the same reply: it names every missing argument with its description, says nothing
was run, and tells the model to call again or answer. Before this, kit tools answered
with a terse `ERROR: netdiag.port.host: required` for the first one only, and some core
tools ran anyway (`search_kb` with no query listed the shelves; `get_container_status`
with no name said "no container matching ''").

**What the measurement showed: nothing, because the failure it was built for does not
happen.** Hard set through the loop on qwen4, four passes each:

| | answer | calls missing arguments |
|---|---|---|
| without the guard | 11, 11, 11, 11 /11 | (not counted) |
| with the guard | 10, 11, 10, 11 /11 | 0, 0, 0, 0 |

- qwen4 made **no** call with missing arguments in 88 tasks. The earlier "it called
  `netdiag_port({})`" was the eval report filling in the last tool the model had called;
  the report now says what happened instead: *stopped after step 1: answered without
  calling netdiag_ping*.
- So the real failure on hard-step-04 is different: told "check the port; if it isn't
  open, find out whether the host is up", the model sometimes answers as soon as the port
  check says "closed" and never checks the host. It happened in 2 of 4 passes with the
  guard and 0 of 4 without, and 1 of 3 each way the hour before: run-to-run noise, since
  the guard never fired. Roughly one run in three overall.
- The guard is kept for what it does on its own: no tool runs on an empty required
  argument, and the reply is the same everywhere. It is a correctness fix, not a measured
  gain for this model. Smaller models, which do drop arguments (see the 2026-12-05
  scores), are where it should show; that is not measured yet.
- Lesson for reading reports: a ✗ line names a call only if the model really made it.

## The tuning ladder (cheapest first)
Each rung is tried only after the one before it has been measured.

1. **Trim the menu.** Fewer tools, fewer wrong picks and no made-up tools. Free; done
   through a profile (`LOYD_TOOLS`, `LOYD_MAX_TOOLS`). Measured: see `kb/pocket-loyd.md`.
2. **Fix the words.** Tool descriptions and the system prompt (`loyd_core.build_system`).
   The shared misses point at wording: when to pass an optional argument, when not to
   call a tool at all. Cheap, and it helps every model at once.
3. **Guard in code.** What a model keeps getting wrong, the loop can catch: the repeat
   guard (after a repeated call the next step has no tools) is the first example.
   Candidates: refuse an unknown tool name with a "did you mean" hint; stop after an
   answer-shaped reply.
4. **Few-shot examples, chosen by measurement** (DSPy, `kb/dspy.md`): pick the examples
   and instructions that score best on the eval sets instead of guessing them.
5. **A LoRA per kit** (BACKLOG "Needs a human"): train on our own rated traces only
   (`loydtrace.py`, `/good` `/bad`, `scripts/export_training.py`; Claude's answers are
   never training data). Keep an adapter only if it beats the untuned model on the same
   eval set, and record that score with it.
6. **Change the model.** Last, because everything above carries over to a new one.

## Where the training data comes from
- **Rated traces**: set `LOYD_TRACE_DIR`, use Loyd, rate answers with `/good` and `/bad`.
  Only local-model answers rated good are exported. This is the slow part: it needs real
  use. Nothing has been exported yet.
- **Eval failures**: every ✗ in a report is a task the model gets wrong today; the fixed
  version is a training example and the case stays in the set as a regression check.
- **Never**: Claude's output, client data, secrets. The export script re-checks the first.

## What we have learned so far
- **Newer beats bigger.** The two older models are the two worst, whatever their size:
  llama3.1:8b called a tool for every one of the six chat questions (it tried to
  `write_file` a poem; the read-only gate would have refused it), and qwen2.5-coder:7b
  did so for three. The Qwen 3.5 and Gemma 4 models, down to 3–5 GB, got those right.
- **The big model has not earned its place on these tasks.** loyd-agent (9B) picks tools
  perfectly but scores lowest of the modern four on answers, and qwen3.5:4b at half the
  size is within one task of it everywhere. Nothing here shows what the 9B buys.
- **The default local model is the weak one.** qwen2.5-coder:7b is what `cli.py` falls
  back to when Claude is unreachable. It is 4–5x faster than the others and fine on plain
  asks, but it is the model most likely to run a tool when it should just answer.
- **Most "answer" misses are one extra call.** The usual failure after the right calls is
  calling another tool (often the same one again) instead of answering. In real use the
  repeat guard catches an exact repeat and forces the answer, and the eval does not model
  that, so the answer column is a strict lower bound, hardest on loyd-agent (four of its
  four misses are this).
- **Shared misses point at wording** (rung 2): three models left `type: MX` off a
  "where does their mail go" lookup, and nearly every model kept digging after the logs
  already named the cause (hard-step-01).
- **Speed is the price.** The models that judge best here take 4–7x longer than
  qwen2.5-coder:7b on the same GPU.

What to do with this (Andrew decides; nothing on Tokyo7 has been changed):
1. Do not drop the 9B yet, and do not promote a small model yet: first score them through
   Loyd's real loop, where the repeat guard and the step limit apply (BACKLOG item).
2. Fix the two wording misses and re-run: it is free and helps every model.
3. Then choose the fallback model on score *and* speed. On today's numbers the candidates
   to replace qwen2.5-coder:7b as the default are qwen3.5:4b and gemma4:e2b.

## Open
- A phone has not been tried: speed and heat there are unknown.
- The hard set is 22 cases written in one sitting. It needs cases from real use.
- No trace has been rated yet, so rungs 4 and 5 have no data.
