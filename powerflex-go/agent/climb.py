"""Live, one-edit-at-a-time optimization under a fixed contract.
Selection only sees the incumbent, request sizes and the gate's verdict.
The matrix and the historical winner are not inputs to the search.
"""

import argparse
import contextlib
import io
import json
import shutil
from pathlib import Path

from runner.prepare import digest
from verify.evaluate import save
from verify.formal import classify
from verify.gate import gate
from verify.upstream import suite

from .loop import origin
from .rewrite import KEYS, bit, edit, names


def agenda(base):
    weights = {k: 0 for k in KEYS}
    for row in base.values():
        sites, _ = classify({**row, "calls": row["sdk"]})
        requests = [q for step in row["steps"] for q in step["http"]]
        for key, r in zip(sites, requests, strict=True):
            if key in weights:
                weights[key] += r["bytes"]
    return sorted(weights.items(), key=lambda x: -x[1])


def run(d, mode, jar, upstream=False):
    root = d / "climb" / mode
    root.mkdir(parents=True)
    patches = root / "proposals"
    patches.mkdir()
    base = origin(d)
    score = {p: x["sdk"] for p, x in base.items()}
    active = 0
    trail = []
    for ix, (key, weight) in enumerate(agenda(base), 1):
        proposal = active | bit(key)
        label = f"{ix:02d}-{key}"
        pp = patches / (label + ".patch")
        pp.write_text(edit(d / "orig", proposal))
        config = argparse.Namespace(
            work=d, patch=pp, mode=mode, deep=True, upstream=False, seeds=500, jar=jar
        )
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            code = gate(config)
        v = json.loads(log.getvalue())
        scratch = Path(v.pop("directory"))
        if v["patch_sha256"] != digest(pp) or (code == 0) != (v["decision"] == "keep-for-review"):
            raise ValueError("proposal identity or decision drift")
        kept = code == 0 and all(v["totals"][p] <= score[p] for p in score) and v["totals"] != score
        if kept:
            active = proposal
            score = v["totals"]
        evidence = root / "checks" / label
        evidence.mkdir(parents=True)
        for f in [
            "evidence.json",
            "grpc-summary.json",
            "grpc-counterexample.json",
            "ordered-summary.json",
            "tlc/proposal.txt",
            "tlc/proposal.cfg",
        ]:
            if (scratch / f).is_file():
                shutil.copyfile(scratch / f, evidence / Path(f).name)
        trial = dict(
            edit=key,
            weight_bytes=weight,
            proposal=proposal,
            kept=kept,
            retained=active,
            cost=score,
            verdict=v,
        )
        trail.append(trial)
        save(root / "trials.json", trail)
        print(
            mode, label, "keep" if kept else "revert", score, v.get("violation", ["pass"])[0], flush=True
        )
    pp = None
    if active:
        pp = root / "winner.patch"
        pp.write_text(edit(d / "orig", active))
        last = next(item for item in reversed(trail) if item["kept"])
        if digest(pp) != last["verdict"]["patch_sha256"]:
            raise ValueError("emitted patch was not tested")
    result = dict(
        mode=mode,
        mask=active,
        edits=names(active),
        winner=digest(pp) if pp else None,
        cost=score,
        trials=len(trail),
        retained=sum(r["kept"] for r in trail),
        tested=sum(r["verdict"]["tested"] for r in trail),
        grpc=sum(r["verdict"].get("grpc", {}).get("tested", 0) for r in trail),
        ordered=sum(r["verdict"].get("grpc", {}).get("ordered", {}).get("tested", 0) for r in trail),
        tlc=sum("tlc" in r["verdict"] for r in trail),
    )
    if upstream:
        record = suite(d, root, "winner-upstream", active, pp)
        result["upstream"] = record
        if not record["pass"]:
            save(root / "blocked.json", result)
            raise RuntimeError("upstream checks rejected the final build")
    save(root / "result.json", result)
    print("candidate" if pp else "keep original", mode, pp or "-", score, flush=True)
    return result
