<!-- source: claude -->
# Crate labels: shelves and breadcrumbs for notes and tools (started 2026-12-18)

Andrew's idea: organise what Loyd knows like record crates (genre, shelf, crate), each level
with a short label saying what is under it. The rule we settled on: **labels are written when
something is filed, and Loyd is never made to walk the levels on every question.** A walk costs
a model turn; a label costs nothing at question time.

## Stages and the rule for shipping one

A stage ships only if its score is no worse and its cost in time is known.

0. Baseline (done 2026-12-18): `scripts/eval_kb.py` and `kb/search_eval.jsonl`.
1. Shelves and breadcrumbs in notes search (done 2026-12-18, below).
2. Breadcrumbs on tool calls (built 2026-12-18, below).
3. Crate-first tool menu (pick a kit, then a tool), pocket profile only, behind a switch.
   Measure with `scripts/eval_tools.py`: score and seconds per task.
4. Tuning pass: use the misses from both evals and the audit log to rewrite weak tool
   descriptions and hide tools nobody calls, one at a time, rescored each time.

## What stage 1 built

- A note's folder is its shelf: `kb`, `kb/runbooks`, and `docs` for the repo's own docs. An
  extra notes directory (`LOYD_KB_DIRS`) is its own shelf.
- `_shelf.txt` in a folder holds a one-line label of what is on that shelf. It is not a note.
- `search_kb` results show the whole path: note, then each heading down to the section.
- `search_kb(shelf=...)` keeps a search to one shelf and the shelves under it. Leaving it out
  searches everything, as before. A wrong shelf, or no match, answers with the shelf list.
- A `#` line inside a code fence is no longer read as a heading (MCP.md had five of these).

## Notes search scores (36 questions, 2026-12-18)

| what | best result right | right in first three | mrr |
|---|---|---|---|
| before | 30/36 | 33/36 | 0.881 |
| after stage 1 | 30/36 | 33/36 | 0.881 |
| after, each question searched on the right shelf (`--shelf-given`) | 31/36 | 33/36 | 0.903 |
| tried, not kept: headings above a section added to its score | 29/36 | 34/36 | 0.876 |
| tried, not kept: plurals folded (profiles = profile) | 29/36 | 35/36 | 0.884 |

What this says:

- **At this size the shelf filter buys one question in 36,** and only when the right shelf is
  already known. Shelves are for reading results and for when the notes grow, not a fix today.
- **The misses are wording, not filing.** The question uses one word and the note another
  (see `scripts/eval_kb.py --misses`). No arrangement of shelves fixes that; better headings
  in the notes, or search by meaning, would.
- **A shelf must not change the word weights.** The first version weighed words within the
  shelf only and scored worse (27/36). Weights now always come from all the notes.
- The numbers were run after adding this note, so it is part of the pile being searched.

## What stage 2 built (2026-12-18)

- The audit line of a `search_kb` call carries a `crumb`: the paths of the first three
  results, or `no match`. Paths and headings only; note text and tool output are never
  logged. `audit_tail` and `/audit` show it after `~`.
- Only tools that can name what they found without quoting it get a crumb (`kb.CRUMBS`,
  wired in `tools._CRUMBS`). Shell output could hold a secret, so `run_shell` gets none.
- `scripts/audit_repeats.py` reads the audit log: repeated calls (same actor, tool and
  arguments inside 10 minutes), waiting on jobs counted apart, which notes get found, and
  which searches found nothing.

## What the audit log says before stage 2

Read off the last 200 lines on panel, 2026-12-17 to 2026-12-18 (a sample by eye, the full
count needs `audit_repeats.py` run where the log lives):

- **Exact repeats are rare,** about one call in a hundred. The measure this stage was meant
  to move starts near zero, so breadcrumbs will not show up as "fewer repeats".
- **Every caller is `mcp:admin1`.** Several sessions run at once under one token, so the log
  cannot tell one session from another. A session cannot see "what I already looked at"
  until callers are told apart (a token per session or agent).
- **The repeated work is the opening routine, not the search:** each new session calls
  `list_projects` and `project_brief` first, and `list_projects` answers with every project
  ever made. That is a tuning item (stage 4) on the hihilabs side, not a Loyd one.
- **Waiting is done by hand:** `run_shell("sleep 25")` then `job_output`, over and over.
  A `wait` option on `job_output` would replace two calls with one (stage 4).

What the crumbs are for, then: the list of searches that found nothing (notes nobody has
written) and the notes that never get found (dead weight), both inputs to stage 4.
