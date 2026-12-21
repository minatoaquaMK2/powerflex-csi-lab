"""Cold vs warm repetitions, with a persistent driver instance per protocol."""

import gzip
import json

from runner.build import compile_test, execute

from .cases import MODES, PROTOS
from .evaluate import pack, save
from .rpc import observe


def score(rows, art):
    cold = json.loads((art / "wire.json").read_text())
    cold["pool_fault"] = json.loads((art / "feedback-wire.json").read_text())
    report = {}
    for tag, lines in rows.items():
        report[tag] = {}
        for p in PROTOS:
            got = [r for r in lines if r["protocol"] == p]
            base = [r for r in rows["original"] if r["protocol"] == p]
            if len(got) != 64:
                raise ValueError(("incomplete burst", tag, p))
            for i, (x, y) in enumerate(zip(got, base, strict=True)):
                if observe(x["steps"]) != observe(y["steps"]) or x["index"] != i:
                    raise ValueError((tag, p, i, "warm effect"))
                if bool(x["cached"]) != bool(i) or x["cached"] != y["cached"]:
                    raise ValueError("cache mismatch")
                if len([q for s in x["steps"] for q in s["http"] if q["method"] == "POST"]) != 2:
                    raise ValueError("missing effect")
                if x["sdk"] != sum(len(s["http"]) for s in x["steps"]):
                    raise ValueError("count mismatch")
            vectors = [[len(s["http"]) for s in x["steps"]] for x in got]
            if vectors[0] != cold[tag][p]["vector"] or any(x != vectors[1] for x in vectors[2:]):
                raise ValueError("unexpected pattern")
            report[tag][p] = dict(
                volumes=len(got),
                cold=vectors[0],
                warm=vectors[1],
                warm_cost=sum(vectors[1]),
                calls=sum(x["sdk"] for x in got),
                base_calls=sum(x["sdk"] for x in base),
                response_bytes=sum(q["bytes"] for x in got for s in x["steps"] for q in s["http"]),
            )
    return report


def run(d, art, collect=True):
    rows = {}
    for tag in ["original", *MODES, "pool_fault"]:
        folder = d / "warm" / tag
        if collect:
            patch = None if tag == "original" else art / "patches" / (tag + ".patch")
            b = compile_test(d, "shadow-" + tag, patch, shadow=True)
            execute(
                d,
                b,
                folder,
                '"$PF_IN/service.test" -test.run "^TestPFWarm$" -test.v >"$PF_OUT/trace.log" 2>&1',
            )
        rows[tag] = [json.loads(x) for x in (folder / "warm.jsonl").read_text().splitlines()]
    (art / "warm.json.gz").write_bytes(gzip.compress(pack(rows), mtime=0))
    report = score(rows, art)
    save(art / "warm.json", report)
    return report
