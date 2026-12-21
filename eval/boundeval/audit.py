"""Offline evidence replay. Does not execute the proposed code."""

import importlib
import tempfile
from pathlib import Path

from .model import diagnostics, evaluate, require, verify
from .runner import apply, extract, grade, hashfile, lock, read, summarize


def replay_policy(s, nodes, kind):
    # Build a strategy directly from its winning edges; no target-source knowledge.
    rows = []
    for w in s["worlds"]:
        trace = []
        node = nodes[0]
        while node["options"]:
            q = node[kind + "_probe"]
            trace.append(q)
            opt = next(o for o in node["options"] if o["q"] == q)
            node = next(nodes[j] for j in opt["children"] if nodes[j]["state"][q] == w["answers"][q])
        # Read the decision from a compatible representative, never the hidden world.
        first = next(
            x
            for x in s["worlds"]
            if all(v is None or x["answers"][q] == v for q, v in enumerate(node["state"]))
        )
        rows.append(dict(result=first["result"], trace=trace))
    return evaluate(s, rows)


def audit(d, require_tlc=False):
    d = Path(d).resolve()
    r = read(d / "report.json")
    name = r["case"]
    require(name.isidentifier(), "case")
    case = importlib.import_module("cases." + name)
    require(read(d / "lock.json") == lock(name), "harness/version drift")
    s = read(d / "contract.json.gz")
    require(s == case.spec(), "spec drift")
    nodes = read(d / "proof.json.gz")
    low = verify(s, nodes)
    require(low == r["lower"] and len(nodes) == r["proof_nodes"], "floor mismatch")
    for k in ["total", "worst"]:
        v = replay_policy(s, nodes, k)
        require(v["valid"] and v[k] == low[k], "policy witness")
    best = "original"
    scores = None

    def traces(f, claimed):
        rows = read(f / "traces.json.gz")
        got = evaluate(s, rows)
        if got["valid"]:
            got["profile"] = diagnostics(s, rows)
            require(got["total"] >= low["total"] and got["worst"] >= low["worst"], "below floor")
        require(all(claimed[k] == v for k, v in got.items()), "trace result mismatch")
        return got

    baseline = traces(d, r["baseline"])
    require(baseline["valid"], "baseline failed")
    scores = baseline["total"], baseline["worst"]
    goal = r["goal"]
    best_time = 0
    saturated = goal == "probes" and r["proposer"] == "AST" and scores == (low["total"], low["worst"])
    require(not saturated or not r["trials"], "unnecessary rewrite")
    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp) / "src"
        extract(case, src)
        require(hashfile(src / case.source) == r["source_sha256"], "source snapshot")
        for i, t in enumerate(r["trials"], 1):
            f = d / f"r{i}"
            p = f / "proposal.patch"
            require(i == t["round"] and t["patch_sha256"] == hashfile(p), "proposal mismatch")
            if t["decision"] == "reject-build-or-test":
                require("error" in t, "missing error")
                continue
            b = Path(temp) / f"src{i}"
            extract(case, b)
            apply(b, case, p)
            cand = t["observed"]
            if (
                "holdout" not in cand
                and "counterexample" in cand
                and "world" not in cand["counterexample"]
            ):
                require(t["decision"] == "reject-contract", "holdout verdict")
                continue
            observed = traces(f, cand)
            if not observed["valid"]:
                decision = "reject-contract"
            elif cand["upstream"] != r["baseline"]["upstream"]:
                decision = "reject-tests"
            elif (
                cand["total"] > scores[0]
                or cand["worst"] > scores[1]
                or (goal == "probes" and (cand["total"], cand["worst"]) == scores)
            ):
                decision = "no-probe-win"
            else:
                timing = summarize(read(f / "clock.json"))
                require(timing == t["timing"], "clock score")
                decision = grade(timing)
                gain = min(t["saving_pct"] for t in timing.values())
                if goal == "time" and decision == "review" and best != "original" and gain <= best_time:
                    decision = "no-timing-progress"
                if decision == "review":
                    best_time = gain
                    scores = cand["total"], cand["worst"]
                    best = f.name
            require(decision == t["decision"], "decision")
    require(r["best"] == best, "best")
    verdict = "saturated" if saturated else "no-improvement" if best == "original" else "review"
    require(verdict == r["decision"], "verdict")
    if best != "original":
        require(hashfile(d / "review.patch") == hashfile(d / best / "proposal.patch"), "wrong winner")
    else:
        require(not (d / "review.patch").exists(), "unexpected promotion")
    if r["tlc"] or require_tlc or (d / "formal.json").exists():
        meta = read(d / "formal.json")
        require(
            meta["proof"] == hashfile(d / "proof.json.gz") and meta["distinct"] == len(nodes),
            "TLC evidence",
        )
        require(
            "No error has been found" in (d / "tlc.txt").read_text()
            and "Invariant Bellman is violated" in (d / "mutant.txt").read_text(),
            "TLC controls",
        )
    print(
        name,
        verdict,
        "floor",
        low["mean"],
        "original",
        baseline["mean"],
        "selected",
        round(scores[0] / low["mass"], 6),
    )
    return r
