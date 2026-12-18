"""Score Mirage (Cactus Compute's 22 MB vision model) on camagent's golden photos.

Two questions, scored separately because a reviewer found Mirage can spot a
label yet invent the words on it:

  1. found  - does Mirage see a nameplate? Scored against golden_items
              ('confirmed' = plate, 'not_plate' = no plate).
  2. read   - on confirmed plates, does the text Mirage reads contain the
              golden brand / model / serial / refrigerant? Plus an
              "unbacked token" rate: model/serial-shaped tokens Mirage read
              that neither the golden label nor minicpm nor qwen saw. That is
              an upper bound on invented text, not a proof of it.

minicpm and qwen (bench_results/h_minicpm, h_qwen3vl) are printed alongside.

Mirage runs on CPU through the cactus-compute package (Apache-2.0). Its engine
and the 21.6 MB mirage.cact weights download from Hugging Face on first use
unless --weights points at a local file. Set CACTUS_TELEMETRY=0 to keep the
package from phoning home (this script sets it).

    python scripts/mirage_golden.py --camagent-db /mnt/user/appdata/camagent/agent/data/agent.db \
        --photos /mnt/user/appdata/camagent/photos [--weights mirage.cact] [--limit N] [--score-only]

Raw Mirage output is cached in bench_results/mirage/per_photo.jsonl, so a
re-run only describes photos it has not seen and --score-only never loads
the model. The first record's top-level keys are printed so the parser below
can be checked against what the engine really returns.
"""
import argparse
import glob
import json
import os
import re
import sqlite3
import sys
import time

os.environ.setdefault("CACTUS_TELEMETRY", "0")

BENCH = "/mnt/user/appdata/camagent/bench_results"
PLATE_WORDS = re.compile(r"name ?plate|data ?plate|rating plate|label|sticker|placard|plate|tag|decal", re.I)
FIELDS = ("brand", "model", "serial")

norm = lambda s: re.sub(r"[^A-Z0-9]", "", str(s or "").upper())
CONF = str.maketrans("OIZSBQ", "012580")
loose = lambda s: norm(s).translate(CONF)
REFRIG = re.compile(r"(410A|454B|407C|134A|(?<!\d)32(?!\d)|(?<!\d)22(?!\d))")


def ref(s):
    m = REFRIG.search(norm(s).replace("R", ""))
    return m.group(1) if m else None


def walk(node, path=()):
    """Yield (path, dict) for every dict in a nested JSON value."""
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from walk(v, path + (k,))
    elif isinstance(node, list):
        for v in node:
            yield from walk(v, path)


def objects(out):
    """(name, score) for each detected object, wherever the engine nests them."""
    seen = []
    for path, d in walk(out):
        if path and path[0] in ("objects", "detections") and isinstance(d.get("name") or d.get("label"), str):
            seen.append((d.get("name") or d.get("label"), d.get("score")))
    return seen


def text_lines(out):
    """Every OCR string Mirage returned, from the text section."""
    lines = []
    for key in ("text", "ocr", "lines"):
        sec = out.get(key) if isinstance(out, dict) else None
        if isinstance(sec, str):
            lines.append(sec)
        for _, d in walk(sec):
            for k in ("text", "string", "value", "content"):
                if isinstance(d.get(k), str):
                    lines.append(d[k])
                    break
        if isinstance(sec, list):
            lines += [s for s in sec if isinstance(s, str)]
    return lines


def found(out, min_lines):
    names = [n for n, _ in objects(out)]
    return any(PLATE_WORDS.search(n) for n in names) or len(text_lines(out)) >= min_lines


def load_bench(name):
    p = f"{BENCH}/{name}/per_photo.jsonl"
    if not os.path.exists(p):
        return {}
    return {json.loads(l)["golden_meta"]["photo_id"]: json.loads(l) for l in open(p)}


def run(a, rows, cache):
    import cactus
    m = cactus.Mirage(weights=a.weights) if a.weights else cactus.Mirage()
    form = json.load(open(a.form)) if a.form else None
    done = 0
    with open(a.out, "a") as fh:
        for pid, status in rows:
            if pid in cache:
                continue
            hit = glob.glob(os.path.join(a.photos, "*", f"{pid}.jpg"))
            if not hit:
                continue
            rec = {"photo_id": pid, "status": status}
            t = time.time()
            try:
                rec["describe"] = m.describe(hit[0], conf=a.conf, text_conf=a.conf, max_text_lines=64)
            except Exception as e:      # one bad photo should not stop the run
                rec["error"] = f"describe: {e}"
            rec["ms"] = round((time.time() - t) * 1000)
            if form and "error" not in rec:
                try:
                    rec["form"] = m.extract(hit[0], form).get("form")
                except Exception as e:
                    rec["form_error"] = str(e)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            cache[pid] = rec
            done += 1
            if done == 1 and "describe" in rec:
                print("first record keys:", sorted(rec["describe"]) if isinstance(rec["describe"], dict) else type(rec["describe"]))
            if done % 25 == 0:
                print(f"  described {done}", flush=True)
    print(f"described {done} new photos")


pct = lambda a, n: f"{100*a/n:5.1f}%" if n else "  n/a"


def score(a, cache):
    recs = [r for r in cache.values() if "describe" in r]
    errs = sum("error" in r for r in cache.values())
    if not recs:
        print("nothing to score")
        return
    ms = sorted(r["ms"] for r in recs)
    print(f"Mirage on {len(recs)} golden photos ({errs} errors), median {ms[len(ms)//2]} ms/photo on this CPU\n")

    # 1. found
    tp = fp = tn = fn = 0
    for r in recs:
        say, truth = found(r["describe"], a.min_lines), r["status"] == "confirmed"
        tp += say and truth; fp += say and not truth; tn += (not say) and (not truth); fn += (not say) and truth
    n = tp + fp + tn + fn
    print("1. FOUND the nameplate (object named label/plate/sticker, or >= %d text lines)" % a.min_lines)
    print(f"   accuracy {pct(tp+tn, n)}  recall {pct(tp, tp+fn)}  precision {pct(tp, tp+fp)}  "
          f"(plates {tp+fn}, non-plates {tn+fp}; false alarms {fp}, misses {fn})")
    formed = [r for r in recs if isinstance(r.get("form"), dict)]
    if formed:
        k = next(iter(formed[0]["form"]))
        right = sum((str(r["form"].get(k)).lower() in ("yes", "true", "1")) == (r["status"] == "confirmed") for r in formed)
        print(f"   form question '{k}': accuracy {pct(right, len(formed))} (n={len(formed)})")

    # 2. read
    M, Q = load_bench("h_minicpm"), load_bench("h_qwen3vl")
    plates = [r for r in recs if r["status"] == "confirmed" and r["photo_id"] in M]
    print(f"\n2. READ the text, {len(plates)} confirmed plates that have golden fields "
          "(golden contains, minicpm / qwen exact field match for comparison)")
    print(f"   {'field':12} {'mirage exact':>13} {'mirage char-fix':>16} {'minicpm':>9} {'qwen':>8}")
    for f in FIELDS:
        g = [r for r in plates if norm(M[r["photo_id"]]["golden"].get(f))]
        blob = {r["photo_id"]: " ".join(text_lines(r["describe"])) for r in g}
        ex = sum(norm(M[r["photo_id"]]["golden"][f]) in norm(blob[r["photo_id"]]) for r in g)
        lo = sum(loose(M[r["photo_id"]]["golden"][f]) in loose(blob[r["photo_id"]]) for r in g)
        mm = sum(norm(M[r["photo_id"]]["predicted"].get(f)) == norm(M[r["photo_id"]]["golden"][f]) for r in g)
        qq = sum(r["photo_id"] in Q and norm(Q[r["photo_id"]]["predicted"].get(f)) == norm(M[r["photo_id"]]["golden"][f]) for r in g)
        print(f"   {f:12} {pct(ex,len(g)):>13} {pct(lo,len(g)):>16} {pct(mm,len(g)):>9} {pct(qq,len(g)):>8}   (n={len(g)})")
    g = [r for r in plates if ref(M[r["photo_id"]]["golden"].get("refrigerant"))]
    ok = sum(ref(M[r["photo_id"]]["golden"]["refrigerant"]) in {ref(t) for t in text_lines(r["describe"])} for r in g)
    print(f"   {'refrigerant':12} {pct(ok,len(g)):>13}   (n={len(g)}, any read line naming the golden refrigerant)")

    # invented text: model/serial-shaped tokens nobody else saw
    shaped = re.compile(r"^(?=.*\d)(?=.*[A-Z])[A-Z0-9]{6,}$")
    tot = unbacked = 0
    for r in plates:
        pid = r["photo_id"]
        known = " ".join(norm(v) for src in (M.get(pid, {}).get("golden", {}), M.get(pid, {}).get("predicted", {}),
                                             Q.get(pid, {}).get("predicted", {})) for v in src.values())
        for tok in {norm(t) for line in text_lines(r["describe"]) for t in line.split()}:
            if shaped.match(tok):
                tot += 1
                unbacked += loose(tok) not in loose(known)
    print(f"   model/serial-shaped tokens Mirage read: {tot}, unbacked by golden/minicpm/qwen: {pct(unbacked, tot)}"
          " (upper bound on invented codes)")
    nonplate = [r for r in recs if r["status"] == "not_plate"]
    noisy = sum(any(shaped.match(norm(t)) for line in text_lines(r["describe"]) for t in line.split()) for r in nonplate)
    print(f"   non-plate photos where Mirage still read a code-shaped token: {pct(noisy, len(nonplate))} (n={len(nonplate)})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camagent-db", required=True)
    ap.add_argument("--photos", required=True)
    ap.add_argument("--weights", help="local mirage.cact; default lets cactus fetch it from Hugging Face")
    ap.add_argument("--form", help="optional JSON form file for a yes/no 'nameplate visible' question")
    ap.add_argument("--out", default=f"{BENCH}/mirage/per_photo.jsonl")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--conf", type=float, default=0.3)
    ap.add_argument("--min-lines", type=int, default=3, help="text lines that count as 'found a plate'")
    ap.add_argument("--score-only", action="store_true")
    a = ap.parse_args()

    with sqlite3.connect(f"file:{a.camagent_db}?mode=ro", uri=True) as c:
        rows = c.execute("SELECT photo_id, status FROM golden_items WHERE status IN ('confirmed', 'not_plate')"
                         " ORDER BY photo_id").fetchall()
    if a.limit:
        rows = rows[:a.limit]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    cache = {}
    if os.path.exists(a.out):
        for l in open(a.out):
            r = json.loads(l)
            cache[r["photo_id"]] = r
    if not a.score_only:
        run(a, rows, cache)
    wanted = {pid for pid, _ in rows}
    score(a, {k: v for k, v in cache.items() if k in wanted})


if __name__ == "__main__":
    sys.exit(main())
