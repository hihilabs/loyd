<!-- source: claude -->
# Vision pipeline accuracy (measured 2026-11-19)

Exact-match scores from the saved benchmark runs (`bench_results/h_minicpm`, `h_qwen3vl`, 154 human-labelled photos). The golden labels still contain known errors (see `golden_second_check_20260922.md`), so these are a floor. Re-run with `python3 scripts/vision_eval.py` on Tokyo7 (no GPU, read-only).

## Exact match per field
| Field | MiniCPM-V (production) | Qwen3-VL 8B | When both agree: share of photos / right |
| --- | --- | --- | --- |
| Brand | 82.4% | 66.4% | 66.4% / 95.2% |
| Model | 41.6% | 34.4% | 22.7% / 88.6% |
| Serial | 49.7% | 51.0% | 36.4% / 96.4% |

The old scorer's "fuzzy hit" counted near-misses as right (model 57%, serial 67%); exact match is what parts and warranty lookups need.

## What the numbers say
- **Agreement is the best signal we have.** When both models read the same value it is right 89–96% of the time. Auto-accept agreed fields; send disagreements to human review.
- **Character fixes barely help** (O/0, I/1, S/5, B/8): model +0, serial +2 points. The errors are misreads and wrong labels (location sticker, factory address), not lookalike characters.
- **Refrigerant: use Qwen and snap to the valid list** (R-410A, R-22, R-32, R-454B, R-407C, R-134A): 36% (production MiniCPM) → 86%.
- **Tonnage from the model's capacity code is not reliable** (35–40% right, because the model number itself is often misread). Keep MiniCPM's read value (56%). Qwen's 11.5% tonnage is a parsing problem, not vision.
- Next measurable step: fix the golden labels from the second-check list, then train a vision LoRA on our own plates (human labels only).

## Mirage (Cactus Compute, 22 MB, CPU) — run 2026-12-18
`scripts/mirage_golden.py` on Tokyo7 CPU, 203 golden photos (164 plates, 39 non-plates), about 1.1 s per photo, GPU untouched. Raw output: `/mnt/user/appdata/mirage-eval/per_photo.jsonl`.

| Question | Mirage | MiniCPM-V | Qwen3-VL |
| --- | --- | --- | --- |
| Found the plate: recall / precision | 98.8% / 89.5% (misses 2, false alarms 19 of 39 non-plates) | | |
| Brand in its text | 43.5% | 82.3% | 66.1% |
| Model in its text (char-fix) | 17.0% (24.2%) | 41.2% | 34.6% |
| Serial in its text (char-fix) | 20.0% (26.0%) | 49.3% | 51.3% |
| Refrigerant named | 32.3% | | |

- **Finding is good, reading is not.** It almost never misses a plate, so it can drop about half of the non-plate photos before the GPU sees them. It cannot replace MiniCPM or Qwen for reading.
- **It invents codes.** 82% of the model/serial-shaped strings it read match nothing in the golden label or either big model. Seen in the raw output: 0 read as 6 (`25HCE466A666`).
- Mirage text is a substring check over all its lines, so it is a looser test than the big models' exact field match: its real reading gap is wider than the table shows.
