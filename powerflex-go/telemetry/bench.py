"""A randomized blocked crossover using genuine upstream HTTP handlers."""

import collections
import csv
import itertools
import json
import math
import random
import statistics

from runner.build import compile_test, execute
from verify.cases import PROTOS
from verify.evaluate import save

TAGS = ["original", "churn", "pool_fault", "late_gate", "guarded"]
DELAYS = [0, 2000, 5000]
FIELDS = "name protocol delay_us block i calls body c_ns a_ns s_ns p_ns".split()


def run(d, art, blocks=20, reps=6):
    rng = random.Random(20261221)
    binaries = {}
    for tag in TAGS:
        patch = None if tag == "original" else art / "patches" / (tag + ".patch")
        binaries[tag + ".test"] = compile_test(d, "bench-" + tag, patch, bench=True)
    cmds = []
    agenda = []
    for block in range(blocks):
        delays = DELAYS[:]
        rng.shuffle(delays)
        for delay in delays:
            order = TAGS[:]
            rng.shuffle(order)
            agenda.append([block, delay, order])
            for tag in order:
                cmds.append(
                    f'PF_DELAY={delay} PF_BLOCK={block} PF_TAG={tag} PF_REPS={reps} "$PF_IN/{tag}.test" -test.run "^TestPFLatency$" >>"$PF_OUT/perf.log" 2>&1'
                )
    save(art / "agenda.json", dict(blocks=blocks, reps=reps, schedule=agenda))
    print("benchmark in progress", len(cmds), "processes", flush=True)
    folder = execute(d, binaries["original.test"], d / "benchmark", "\n".join(cmds), binaries=binaries)
    (art / "latency.csv").write_text(",".join(FIELDS) + "\n" + (folder / "samples.csv").read_text())
    return analyze(art)


def percentile(xs, p):
    return sorted(xs)[math.ceil(len(xs) * p) - 1]


def analyze(art):
    info = json.loads((art / "agenda.json").read_text())
    n = info["blocks"]
    reps = info["reps"]
    ref = json.loads((art / "wire.json").read_text())
    ref["pool_fault"] = json.loads((art / "feedback-wire.json").read_text())
    with (art / "latency.csv").open() as f:
        rows = list(csv.DictReader(f))
    if len(rows) != n * reps * len(TAGS) * len(PROTOS) * len(DELAYS):
        raise ValueError("missing measurements")
    data = collections.defaultdict(dict)
    stages = collections.defaultdict(list)
    for r in rows:
        key = (r["name"], r["protocol"], int(r["delay_us"]))
        record = ref[key[0]][key[1]]
        # In the first cold SDC run Dell encodes a nil sdcMappings slice as
        # "null". getHandler reuses slice[:0] after a warmup, encoded as "[]".
        # Each unmapped detail thus loses exactly 2 bytes. Check this offset,
        # not a free tolerance. NVMe's cold comparison runs after SDC.
        cold_nil = (
            sum(
                q["method"] == "GET" and "/instances/Volume::" in q["path"]
                for s in record["steps"]
                if s["stage"] in ("C", "A")
                for q in s["http"]
            )
            if key[1] == "sdc"
            else 0
        )
        warm_bytes = record["responses_bytes"] - 2 * cold_nil
        if int(r["calls"]) != record["calls"] or int(r["body"]) != warm_bytes:
            raise ValueError(("cost drift", r, record["calls"], warm_bytes))
        i = (int(r["block"]), int(r["i"]))
        if i in data[key]:
            raise ValueError("duplicate")
        each = [int(r[k + "_ns"]) / 1e6 for k in "casp"]
        data[key][i] = sum(each)
        stages[key].append(each)
    out = {}
    randomgen = random.Random(799)
    for tag, p, delay in itertools.product(TAGS, PROTOS, DELAYS):
        key = (tag, p, delay)
        xs = data[key]
        orig = data["original", p, delay]
        if len(xs) != n * reps:
            raise ValueError("incomplete block")
        st = statistics.median
        grouped = lambda d: [st(d[b, i] for i in range(reps)) for b in range(n)]
        base, each = grouped(orig), grouped(xs)
        ratios = [1 - b / a for a, b in zip(base, each)]
        boot = [100 * st(randomgen.choices(ratios, k=n)) for _ in range(2000)]
        vals = list(xs.values())
        out.setdefault(tag, {}).setdefault(p, {})[delay] = dict(
            samples=len(xs),
            median_ms=st(vals),
            p95_ms=percentile(vals, 0.95),
            stage_median_ms=[st(x) for x in zip(*stages[key])],
            paired_reduction_pct=100 * st(ratios),
            interval=[percentile(boot, 0.025), percentile(boot, 0.975)],
        )
    save(art / "latency.json", out)
    return out
