"""scripts/eval_kb.py: the shipped notes-search set stays valid, scoring rules, and a floor
on the score so a change to kb.py that makes search worse fails here."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import eval_kb as ev  # noqa: E402
import kb  # noqa: E402


def test_shipped_set_is_valid_and_points_at_real_sections():
    cases = ev.load(ev.DEFAULT)
    assert len(cases) >= 30
    ev.check_targets(cases, kb.section_names())


def test_score_does_not_fall_below_the_recorded_baseline():
    # baseline 2026-12-18: 30/36 · 33/36 · 0.881. By 2026-12-29 the docs had grown (MAP.md
    # most of all) and it fell to 27 · 32 · 0.824; pointer-page weight and headings x3 bring
    # it to 29 · 34 · 0.866. Re-recorded there rather than tuning k1/b to these 36 questions.
    s = ev.summary(ev.run(ev.load(ev.DEFAULT)))
    assert s["top1"] >= 29 and s["top3"] >= 34 and s["mrr"] >= 0.86


def test_rank_and_accept():
    case = {"id": "x", "q": "q", "note": "a.md", "heading": "Deploy", "accept": [["b.md", "Rollback"]]}
    assert ev.rank_of(case, [(1, "c.md", "Deploy", ""), (1, "a.md", "3. deploy it", "")]) == 2
    assert ev.rank_of(case, [(1, "b.md", "Rollback by hand", "")]) == 1
    assert ev.rank_of(case, [(1, "a.md", "Other", "")]) == 0


def test_summary_counts():
    rows = [{"rank": 1}, {"rank": 3}, {"rank": 0}, {"rank": 4}]
    assert ev.summary(rows) == {"cases": 4, "top1": 1, "top3": 2, "mrr": round((1 + 1 / 3 + 1 / 4) / 4, 3)}


def test_shelf_is_passed_to_the_search():
    seen = []
    ev.run([{"id": "x", "q": "q", "note": "a.md", "heading": "h", "shelf": "kb"},
            {"id": "y", "q": "q", "note": "a.md", "heading": "h"}],
           lambda q, n, **kw: seen.append(kw) or [])
    assert seen == [{"shelf": "kb"}, {}]


@pytest.mark.parametrize("line,msg", [
    ('{"id": "a", "q": "x", "note": "n.md"}', "'heading' is missing"),
    ('not json', "not JSON"),
    ('{"id": "a", "q": "x", "note": "n.md", "heading": "h", "accept": ["n.md"]}', "[note, heading]"),
])
def test_bad_lines_are_refused(tmp_path, line, msg):
    p = tmp_path / "e.jsonl"
    p.write_text(line + "\n")
    with pytest.raises(ev.EvalError) as e:
        ev.load(str(p))
    assert msg in str(e.value)


def test_duplicate_id_and_missing_target(tmp_path):
    p = tmp_path / "e.jsonl"
    row = {"id": "a", "q": "x", "note": "n.md", "heading": "h"}
    p.write_text(json.dumps(row) + "\n" + json.dumps(row) + "\n")
    with pytest.raises(ev.EvalError):
        ev.load(str(p))
    with pytest.raises(ev.EvalError) as e:
        ev.check_targets([row], [("n.md", "zzz"), ("m.md", "h")])
    assert "no section matches" in str(e.value)


def test_main_prints_scores_and_exit_codes(capsys, tmp_path):
    assert ev.main(["--misses"]) == 0
    assert "notes search: top1" in capsys.readouterr().out
    assert ev.main(["--shelf-given", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["cases"] >= 30
    assert ev.main(["--file", str(tmp_path / "none.jsonl")]) == 2
