"""Is the graphics card busy, not counting Loyd himself?

When Loyd's local model runs on the card he is asked about, the raw nvidia-smi numbers mostly
show his own work, and a small model reads them as "the GPU is busy" (Binsky-Box,
2026-12-26: a hint next to the numbers was ignored, so this states the answer). While a tool
runs his model is idle, so: wait until his own load has drained from the reading, then say
how much memory is his and how much is everyone else's. Used by tools.py for ops_gpu_status
when Loyd acts on his own machine. Stdlib only.
"""
import json
import os
import re
import time
import urllib.request

SETTLE_S = 2.0        # nvidia-smi averages up to the last second; give it a clean one
BUSY_PCT = 30         # a desktop with browsers can touch 18% on its own (Binsky-Box)


def own_models(url=None, timeout=2):
    """[(name, bytes on the card)] loaded in Loyd's Ollama; [] when there is none to ask."""
    if (os.getenv("LOYD_LLM_API", "") or "ollama").strip().lower() != "ollama":
        return []
    url = (url or os.getenv("OLLAMA_URL", "")).rstrip("/")
    if not url:
        return []
    try:
        with urllib.request.urlopen(url + "/api/ps", timeout=timeout) as r:
            models = json.loads(r.read()).get("models") or []
        return [(m.get("name", "?"), int(m["size_vram"])) for m in models if m.get("size_vram")]
    except Exception:                                    # noqa: BLE001: the plain numbers still go out
        return []


def summary(report, mine):
    """One plain verdict from ops_gpu_status output and Loyd's own loaded models ('' if unsure)."""
    rows = re.findall(r"^\d+, .+?, (\d+) MiB, (\d+) MiB, (\d+) %", report, re.M)
    if len(rows) != 1 or not mine:                       # several cards: can't tell which one is his
        return ""
    used, total, util = (int(x) for x in rows[0])
    own = sum(b for _, b in mine) / 2**20
    if own > used:                                       # not the same card, or a stale reading
        return ""
    verdict = "BUSY with other programs" if util >= BUSY_PCT else "NOT busy"
    return (f"Answer: apart from Loyd, the GPU is {verdict} ({util}% load measured while Loyd's model was idle). "
            f"Memory: {used / 1024:.1f} of {total / 1024:.1f} GB in use, of which Loyd's own model "
            f"({', '.join(n for n, _ in mine)}) holds {own / 1024:.1f} GB and everything else "
            f"{(used - own) / 1024:.1f} GB.")


def wrap(run, settle=SETTLE_S):
    def gpu_status(a, ro):
        mine = own_models()
        if mine:
            time.sleep(settle)
        out = run(a, ro)
        line = summary(out, mine)
        return f"{line}\n\n{out}" if line else out
    return gpu_status
