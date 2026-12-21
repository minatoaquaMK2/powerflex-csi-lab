"""Persistent CSI client benchmark with paired, balanced orders."""

import gzip
import itertools
import json
import random
import statistics

from runner.build import compile_test, execute
from runner.prepare import ROOT
from verify.evaluate import save

from .bench import percentile

TAGS = ("original", "churn", "pool_fault")
CELLS = (("nvme", 0, 24), ("sdc", 0, 24), ("nvme", 5000, 6))


def agenda():
    rng = random.Random(91302)
    batches = []
    for p, delay, n in CELLS:
        orders = list(itertools.permutations(TAGS)) * (n // 6)
        rng.shuffle(orders)
        batches.extend((p, delay, i, o) for i, o in enumerate(orders))
    rng.shuffle(batches)
    return [[p, delay, i, tag] for p, delay, i, order in batches for tag in order]


def run(d):
    root = d / "stream"
    root.mkdir()
    bins = {
        k + ".test": compile_test(
            d, "stream-" + k, None if k == "original" else ROOT / "patches" / (k + ".patch"), stream=True
        )
        for k in TAGS
    }
    commands = []
    for p, delay, i, k in agenda():
        commands.append(
            f'PF_TAG={k} PF_PROTO={p} PF_DELAY={delay} PF_BLOCK={i} "$PF_IN/{k}.test" -test.run "^TestPFStream$" >>"$PF_OUT/test.log" 2>&1'
        )
    print("running", len(commands), "batches of 64 volumes", flush=True)
    h = execute(d, bins["original.test"], root / "run", "\n".join(commands), binaries=bins)
    out = root / "evidence"
    out.mkdir()
    (out / "stream.jsonl.gz").write_bytes(
        gzip.compress((h / "stream.jsonl").read_bytes(), compresslevel=5, mtime=0)
    )
    save(out / "stream.json", analyze(out))
    print("stream verified", out, flush=True)


def analyze(out):
    ref = json.loads(gzip.decompress((ROOT / "results/warm.json.gz").read_bytes()))
    ordered = agenda()
    cells = {}
    with gzip.open(out / "stream.jsonl.gz") as rows:
        for (p, delay, i, k), line in zip(ordered, rows, strict=True):
            r = json.loads(line)
            if [r[q] for q in ("protocol", "delay_us", "block", "tag")] != [p, delay, i, k]:
                raise ValueError("unexpected benchmark order")
            volumes = r["volumes"]
            expected = [x for x in ref[k] if x["protocol"] == p]
            if len(volumes) != 64 or r["ns"] < sum(v["ns"] for v in volumes):
                raise ValueError("batch clock")
            cells[p, delay, i, k] = (r["ns"] / 1e9, [v["ns"] / 1e6 for v in volumes])
            for x, y in zip(volumes, expected, strict=True):
                x["protocol"] = p
                if x.pop("ns") < sum(t["ns"] for t in x["steps"]):
                    raise ValueError("volume clock")
                for t in x["steps"]:
                    if t["ns"] <= 0:
                        raise ValueError("RPC clock")
                    t["ns"] = 0
                if x != y:
                    raise ValueError(("gRPC vs warm trace", p, delay, i, k, x["index"]))
    med = statistics.median
    rng = random.Random(3039)
    results = {}
    for p, delay, n in CELLS:
        for k in TAGS:
            times = [cells[p, delay, i, k][0] for i in range(n)]
            ref_times = [cells[p, delay, i, "original"][0] for i in range(n)]
            volumes = [t for i in range(n) for t in cells[p, delay, i, k][1]]
            gain = [100 * (a / b - 1) for a, b in zip(ref_times, times)]
            boot = [med(rng.choices(gain, k=n)) for _ in range(5000)]
            results.setdefault(p, {}).setdefault(str(delay), {})[k] = dict(
                blocks=n,
                volumes=len(volumes),
                median_batch_s=med(times),
                median_vol_per_s=med(64 / t for t in times),
                p50_ms=med(volumes),
                p95_ms=percentile(volumes, 0.95),
                paired_rate_gain_pct=med(gain),
                interval=[percentile(boot, 0.025), percentile(boot, 0.975)],
            )
    contrasts = {}
    for p, delay, n in CELLS:
        pairs = [
            100 * (cells[p, delay, i, "pool_fault"][0] / cells[p, delay, i, "churn"][0] - 1)
            for i in range(n)
        ]
        rng = random.Random(617)
        boot = [med(rng.choices(pairs, k=n)) for _ in range(5000)]
        contrasts.setdefault(p, {})[str(delay)] = dict(
            paired_rate_gain_pct=med(pairs),
            wins=sum(x > 0 for x in pairs),
            interval=[percentile(boot, 0.025), percentile(boot, 0.975)],
        )
    return dict(
        batches=len(ordered),
        volumes=len(ordered) * 64,
        measurements=results,
        churn_vs_pool_fault=contrasts,
    )
