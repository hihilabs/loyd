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
```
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
(first run in progress on 2026-12-05; table to follow)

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
(to follow with the first hard-set scores)

## Open
- A phone has not been tried: speed and heat there are unknown.
- The hard set is 22 cases written in one sitting. It needs cases from real use.
- No trace has been rated yet, so rungs 4 and 5 have no data.
