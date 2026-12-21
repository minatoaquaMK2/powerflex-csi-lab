"""Online metric-guided hill climb. Each trial is a fresh static Go patch.

The separate matrix experiment can certify finite optimality, but is not read
by this loop. Probe costs are visible only after the acceptance tests pass.
"""

import json
import time

from runner.build import WIRE, batch, compile_test, execute
from runner.prepare import ROOT, digest
from verify.cases import PROTOS, challenges, grid, seed, train
from verify.evaluate import save
from verify.shadow import counts, judge

from .rewrite import KEYS, bit, edit


def check_frozen():
    for l in (ROOT / "contract_v1.sha256").read_text().splitlines():
        sha, p = l.split(None, 1)
        if digest(ROOT / p) != sha:
            raise RuntimeError("frozen test drift in " + p)


def suite(mode, n):
    tests = []
    for p in PROTOS:
        current = "churn" if mode == "pool_fault" else mode
        tests += train(p, current)
        if mode == "pool_fault":
            tests += [v for v in challenges(p) if not set(v["flags"]) & {"oldID", "stale"}]
        tests += grid(p, current)
        tests += [seed(p, current, x) for x in range(410000, 410000 + n)]
    return tests


def fast_gate(d, folder, patch, mode="churn", n=500, wire=True):
    check_frozen()
    start = time.monotonic()
    plan = suite(mode, n)
    folder.mkdir(parents=True, exist_ok=True)
    baseline_mode = "churn" if mode == "pool_fault" else mode
    binary = compile_test(d, "gate-dst", patch, dst=True)
    rows = batch(d, binary, folder / "cases", plan)
    failures = []
    for case, r in zip(plan, rows, strict=True):
        err = judge(case, r, baseline_mode, True)
        if err:
            failures.append((case, err))
    result = {
        "patch_sha256": digest(patch) if patch else None,
        "mode": mode,
        "tested": len(rows),
        "failures": len(failures),
        "accepted": not failures,
        "totals": None,
    }
    if failures:
        # Prefer a small reproducer. A diagnostic replay must give the same violation.
        sc, ex = min(
            failures, key=lambda x: len(x[0]["flags"]) + len(x[0]["lose"]) + int(x[0]["busy"] != 0)
        )
        sample = batch(d, binary, folder / "first-failure", [sc], keep=True)[0]
        if judge(sc, sample, baseline_mode, True) != ex:
            raise ValueError("failure did not reproduce")
        save(folder / "evidence.json", dict(schedule=sc, violation=ex, execution=sample))
        result.update(schedule=sc, violation=ex)
    else:
        if wire:
            independent = compile_test(d, "gate-wire", patch)
            dest = execute(d, independent, folder / "wire", WIRE)
            measured = list(map(json.loads, (dest / "wire.jsonl").read_text().splitlines()))
            totals = {}
            for rec in measured:
                p = rec["protocol"]
                normal = next(x for x in rows if x["id"] == p + "/normal")
                if counts(normal) != [len(s["http"]) for s in rec["steps"]]:
                    raise ValueError("cost mismatch")
                # A fast gate uses a pinned upstream reference to check the complete receipt,
                # requested side effects, mapping ID, initiator targets and final bind.
                base = json.loads((d / "origin-wire.json").read_text())[p]

                def observed(steps):
                    return (
                        [{k: v for k, v in s.items() if k not in {"http", "ns"}} for s in steps],
                        [
                            (x["path"], x["body"])
                            for s in steps
                            for x in s["http"]
                            if x["method"] == "POST"
                        ],
                    )

                if observed(rec["steps"]) != observed(base["steps"]):
                    raise ValueError("upstream wire mismatch " + p)
                totals[p] = rec["sdk"]
            if set(totals) != set(PROTOS):
                raise ValueError("missing protocol")
            result["totals"] = totals
    result["seconds"] = round(time.monotonic() - start, 3)
    save(folder / "verdict.json", result)
    return result


def origin(d):
    if not (d / "origin-wire.json").exists():
        binary = compile_test(d, "origin-wire")
        folder = execute(d, binary, d / "gate-origin", WIRE)
        save(
            d / "origin-wire.json",
            {
                x["protocol"]: x
                for x in map(json.loads, (folder / "wire.jsonl").read_text().splitlines())
            },
        )
    return json.loads((d / "origin-wire.json").read_text())


def climb(d, art, n=500):
    from verify.formal import classify

    traffic = origin(d)
    weight = {k: 0 for k in KEYS}
    score = {p: rec["sdk"] for p, rec in traffic.items()}
    for p, rec in traffic.items():
        sites, _ = classify({**rec, "calls": rec["sdk"]})
        for k, event in zip(sites, [q for s in rec["steps"] for q in s["http"]], strict=True):
            if k in weight:
                weight[k] += event["bytes"]
    trail = []
    cur = 0
    for key in sorted(KEYS, key=lambda k: -weight[k]):
        proposal = cur | bit(key)
        idx = len(trail)
        folder = d / "online" / str(idx)
        folder.mkdir(parents=True, exist_ok=True)
        patch = folder / "trial.patch"
        patch.write_text(edit(d / "orig", proposal))
        decision = fast_gate(d, folder, patch, n=n)
        accepted = decision["accepted"] and sum(decision["totals"].values()) < sum(score.values())
        if accepted:
            cur = proposal
            score = decision["totals"]
        row = dict(
            edit=key,
            weight_bytes=weight[key],
            proposal=proposal,
            retained=cur,
            cost=score,
            kept=accepted,
            **decision,
        )
        trail.append(row)
        if not accepted and (folder / "evidence.json").is_file():
            save(art / "online" / (key + ".json"), json.loads((folder / "evidence.json").read_text()))
        save(art / "online.json", trail)
        print(key, accepted, cur, score, decision.get("violation"), flush=True)
    emitted = edit(d / "orig", cur)
    (art / "online").mkdir(exist_ok=True)
    (art / "online/winner.patch").write_text(emitted)
    selected = art / "patches/churn.patch"
    if selected.exists() and emitted != selected.read_text():
        raise RuntimeError("online and exhaustive winners differ")
    return trail
