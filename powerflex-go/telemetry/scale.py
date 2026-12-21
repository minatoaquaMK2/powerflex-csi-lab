"""An independent sensitivity study. Only ControllerPublishVolume is timed.
The host list uses a padded fixture. No injected network delay.
"""

import collections
import csv
import json
import random
import statistics

from runner.build import compile_test, execute
from verify.evaluate import save

from .bench import percentile

TAGS = ["original", "pool_fault"]
SIZES = [11, 128, 1024]
COLS = "tag n block i calls lists list_bytes total_bytes ns alloc_per_publish"


def run(d, art, blocks=20, reps=6, direct=False):
    bins = {}
    tags = ["original", "direct"] if direct else TAGS
    for name in tags:
        patch = None if name == "original" else art / "patches" / (name + ".patch")
        bins[name + ".test"] = compile_test(d, "scale-" + name, patch, scale=True)
    # Balanced AB/BA order independently shuffled for each list length.
    if blocks % 2:
        raise ValueError("use an even number of blocks")
    rng = random.Random(5271)
    order = {n: rng.sample([0, 1] * (blocks // 2), blocks) for n in SIZES}
    cmds = []
    agenda = []
    for i in range(blocks):
        for n in rng.sample(SIZES, len(SIZES)):
            for tag in tags if order[n][i] == 0 else tags[::-1]:
                agenda.append((tag, n, i))
                cmds.append(
                    f'PF_TAG={tag} PF_N={n} PF_BLOCK={i} PF_REPS={reps} "$PF_IN/{tag}.test" -test.run "^TestPFScale$" >>"$PF_OUT/scale.log" 2>&1'
                )
    save(art / "scale-agenda.json", dict(blocks=blocks, reps=reps, order=agenda))
    h = execute(
        d,
        bins["original.test"],
        d / ("scale-direct" if direct else "scale"),
        "\n".join(cmds),
        binaries=bins,
    )
    (art / "scale.csv").write_text(COLS.replace(" ", ",") + "\n" + (h / "scale.csv").read_text())
    data = analyze(art)
    save(art / "scale.json", data)
    return data


def analyze(art):
    info = json.loads((art / "scale-agenda.json").read_text())
    direct = any(x[0] == "direct" for x in info["order"])
    tags = ["original", "direct"] if direct else TAGS
    blocks = info["blocks"]
    reps = info["reps"]
    with (art / "scale.csv").open() as f:
        rows = list(csv.DictReader(f))
    if len(rows) != len(info["order"]) * reps:
        raise ValueError("incomplete benchmark")
    group = collections.defaultdict(list)
    for i, r in enumerate(rows):
        t = r.pop("tag")
        x = {k: int(v) for k, v in r.items()}
        b = x["block"]
        if (
            x["i"] != i % reps
            or [t, x["n"], b] != info["order"][i // reps]
            or x["lists"] != (2 if t == "pool_fault" else 3)
            or x["calls"] != x["lists"] + 2
        ):
            raise ValueError(("bad scale row", x))
        group[t, x["n"], b].append(x)
    rng = random.Random(931)
    st = statistics.median
    out = {}
    for n in SIZES:
        result = {}
        paired = []
        for tag in tags:
            cells = [group[tag, n, b] for b in range(blocks)]
            if any(len(xs) != reps for xs in cells):
                raise ValueError("missing block")
            gs = sum(cells, [])
            values = [x["ns"] / 1e6 for x in gs]
            get = lambda k: next(iter(set(x[k] for x in gs)))
            if any(x[k] != get(k) for x in gs for k in ("list_bytes", "total_bytes")):
                raise ValueError("byte drift")
            result[tag] = dict(
                median_ms=st(values),
                p95_ms=percentile(values, 0.95),
                samples=len(values),
                list_bytes=get("list_bytes"),
                total_bytes=get("total_bytes"),
                calls=get("calls"),
                alloc_per_publish=st(x[0]["alloc_per_publish"] for x in cells),
            )
            paired.append([st(x["ns"] for x in cell) for cell in cells])
        if result["original"]["total_bytes"] - result[tags[1]]["total_bytes"] != (
            0 if direct else result["original"]["list_bytes"]
        ):
            raise ValueError("unexpected host list byte difference")
        ratios = [100 * (1 - b / a) for a, b in zip(*paired)]
        dist = [st(rng.choices(ratios, k=blocks)) for _ in range(2000)]
        result.update(
            paired_reduction_pct=st(ratios), interval=[percentile(dist, 0.025), percentile(dist, 0.975)]
        )
        out[str(n)] = result
    return out
