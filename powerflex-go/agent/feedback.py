"""Promote the first out-of-envelope observation into the next acceptance suite.
The compiler/search matrix already contains the raw counterexamples but v1
used only the agreed contract. Under v2 we demand receipt compatibility even
if the reverse pool lookup fails or sees a different canonical name.
"""

import collections
import csv
import gzip
import json

from runner.build import WIRE, batch, compile_test, digest, execute
from verify.cases import PROTOS, challenges, grid, seed, train
from verify.evaluate import pack, save
from verify.shadow import judge, semantic

from .rewrite import edit, names


def advance(d, art):
    out = json.loads((art / "outside.json").read_text())
    r = {}
    mask = 0
    with (art / "matrix.csv").open() as f:
        rows = list(csv.DictReader(f))
    for p in PROTOS:
        reg = [
            v["case"]["id"]
            for v in out["churn"][p]
            if v["base_violation"] is None and v["candidate_violation"]
        ]
        if not reg:
            raise ValueError("missing discriminating examples")
        before = [v for v in rows if v["protocol"] == p and not v["first_failure_churn"]]
        survivors = [v for v in before if not set(v["extra_failures"].split()) & set(reg)]
        best = min(survivors, key=lambda v: (int(v["normal_requests"]), int(v["mask"])))
        mask |= int(best["mask"])
        r[p] = dict(
            promoted=reg,
            prior=[int(v["mask"]) for v in before],
            survivors=[int(v["mask"]) for v in survivors],
            winner=int(best["mask"]),
            requests=int(best["normal_requests"]),
        )
    patch = art / "patches" / "pool_fault.patch"
    patch.write_text(edit(d / "orig", mask))
    r.update(mask=mask, edits=names(mask), sha256=digest(patch))
    save(art / "feedback.json", r)
    return r


def extra_cases(p, n=5000):
    core = (
        train(p, "churn")
        + grid(p, "churn")
        + [c for c in challenges(p) if not set(c["flags"]) & {"stale", "oldID"}]
    )
    for i in range(950000, 950000 + n):
        c = seed(p, "churn", i)
        if i % 3:
            c["flags"] = sorted(
                (set(c["flags"]) - {"warm"}) | {"reverseErr" if i % 3 == 1 else "rename"}
            )
        core.append(c)
    return core


def verify(d, art, n=5000):
    info = advance(d, art)
    tag = "pool_fault"
    patch = art / "patches" / (tag + ".patch")
    binary = compile_test(d, "release-wire-" + tag, patch)
    wdir = execute(d, binary, d / "wire" / tag, WIRE)
    wire = json.loads((art / "wire.json").read_text())
    expanded = {}
    for rec in map(json.loads, (wdir / "wire.jsonl").read_text().splitlines()):
        p = rec["protocol"]

        def observable(steps):
            return (
                [{k: v for k, v in s.items() if k not in ("http", "ns")} for s in steps],
                [a for s in steps for a in s["http"] if a["method"] == "POST"],
            )

        if observable(rec["steps"]) != observable(wire["original"][p]["steps"]):
            raise ValueError("v2 wire mismatch")
        vec = [len(x["http"]) for x in rec["steps"]]
        if sum(vec) != info[p]["requests"] or sum(vec) != rec["sdk"]:
            raise ValueError("v2 cost")
        expanded[p] = dict(
            calls=sum(vec),
            vector=vec,
            steps=rec["steps"],
            sdk=rec["sdk"],
            posts=2,
            responses_bytes=sum(x["bytes"] for s in rec["steps"] for x in s["http"]),
        )
    save(art / "feedback-wire.json", expanded)
    b = compile_test(d, "release-dst-" + tag, patch, dst=True)
    for p in PROTOS:
        cs = extra_cases(p, n)
        diff = collections.Counter()
        reached = 0
        tot = [0, 0]
        with gzip.GzipFile(
            str(art / "traces" / (tag + "-" + p + ".jsonl.gz")), mode="wb", compresslevel=5, mtime=0
        ) as z:
            for k in range(0, len(cs), 3500):
                plan = cs[k : k + 3500]
                h = d / "validation" / (tag + "-" + p) / str(k)
                base = batch(d, d / "bin/release-dst-original.test", h / "base", plan)
                cand = batch(d, b, h / "static", plan)
                dyn = batch(d, d / "bin/search.test", h / "dynamic", plan, [info["mask"]])
                for c, a, v, hrow in zip(plan, base, cand, dyn, strict=True):
                    for x in [a, v]:
                        err = judge(c, x, "churn", True)
                        if err:
                            raise RuntimeError((c, err))
                    if semantic(a) != semantic(v) or {**hrow, "mask": 0} != v:
                        raise RuntimeError(("v2 differential", c))
                    if set(c["flags"]) & {"reverseErr", "rename"} and any(
                        o.startswith("C.poolName") for o in a["steps"][0]["ops"]
                    ):
                        reached += 1
                    z.write(pack([c, a, v]) + b"\n")
                    tot[0] += a["calls"]
                    tot[1] += v["calls"]
                    diff[a["calls"] - v["calls"]] += 1
        info[p].update(
            pairs=len(cs),
            seeds=n,
            reached=reached,
            base_calls=tot[0],
            candidate_calls=tot[1],
            saved_calls=dict(diff),
            divergences=0,
        )
        print(tag, p, info[p], flush=True)
    save(art / "feedback.json", info)
    return info
