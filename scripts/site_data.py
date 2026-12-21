"""Derive the public charts from locked observations. No network or Go required."""
import argparse
import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GO = ROOT / "powerflex-go/results"
OPEN = ROOT / "powerflex-open/results"
DEST = ROOT / "docs/data.js"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def minimum(r):
    # Independent exhaustive check of the recorded time-limited witnesses.
    universe = sorted(set(r["baseline"]) - set(r["writes"]))
    rows = [set(w["reads"]) for w in r["witnesses"]]
    for size in range(len(universe) + 1):
        for chosen in itertools.combinations(universe, size):
            if all(row.intersection(chosen) for row in rows):
                return size + len(r["writes"])
    raise ValueError("uncovered state pair")


def dataset():
    low = load(GO / "lower.json")
    extra = load(GO / "feedback-bound.json")
    wire = load(GO / "wire.json")
    ordinal = load(GO / "ordinal.json")["including_exhaustion"]
    wire["pool_fault"] = load(GO / "feedback-wire.json")
    wire["exact_slots"] = wire["original"]
    bounds = {}
    for p in ("nvme", "sdc"):
        base = low["guarded"][p]["baseline"]
        rows = []
        for m in ("guarded", "late_gate", "churn", "pool_fault", "exact_slots"):
            if m in low:
                r = low[m][p]
                sites, n = r["wire"], r["lower"]
                assert n == minimum(r)
            else:
                r = extra[m][p]
                sites, n = r["sites"], r["requests"]
            w = wire[m][p]
            assert n == len(sites) == w["calls"] == w["sdk"]
            assert w["posts"] == 2 and set(sites).issubset(base)
            assert len(w["steps"]) == 4
            for s in w["steps"]:
                assert len(s["http"]) == sum(x.startswith(s["stage"] + ".") for x in sites)
            if m == "exact_slots":
                assert ordinal[p]["lower"] == n
                assert n == load(OPEN / "replication/gate.json")["totals"][p]
            rows.append(dict(mode=m, sites=sites, floor=n))
        bounds[p] = dict(base=base, rows=rows)
    speed = {k: v["vol_s"] for k, v in load(OPEN / "replication/stream/summary.json").items()}
    delay = load(OPEN / "delay/summary.json")
    speed["delay"] = dict(**delay["vol_s"], gain=delay["gain"], ci=delay["ci"],
                          blocks=len(delay["rates"]["ref"]))
    timing = load(OPEN / "replication/confirm/summary.json")
    return dict(bounds=bounds, speed=speed, timing=timing)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    payload = "const lab = " + json.dumps(dataset(), ensure_ascii=False, indent=2) + ";\n"
    if args.check:
        if DEST.read_text() != payload:
            raise SystemExit("Regenerate docs/data.js with python3 scripts/site_data.py")
    else:
        DEST.write_text(payload)
    print("10 contract/protocol combinations and benchmark records checked")

