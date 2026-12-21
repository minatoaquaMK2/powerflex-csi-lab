"""Counterexample-guided synthesis over a measured table of compiled Go runs.

The expensive environment is vectorized. We execute the entire small matrix
up front so the optimizer cannot choose its own cases. It sees only measured
normal costs, then the first failing case for its current proposal. A failing
case becomes a permanent constraint for every subsequent proposal.
"""

import csv
import json

from runner.build import DST, compile_test, digest, execute
from verify.cases import MODES, PROTOS, challenges, promotion, train
from verify.shadow import counts, judge

from .rewrite import KEYS, edit, masks, names


def collect(d, matrix):
    patch = d / "all.patch"
    patch.write_text(edit(d / "orig"))
    binary = compile_test(d, "search", patch, dst=True, search=True)
    for p in PROTOS:
        cs = promotion(p)
        for start in range(0, len(masks(p)), 256):
            ms = list(masks(p))[start : start + 256]
            dst = matrix / (p + str(start))
            spec = dict(cases=cs, masks=ms, keep=False)
            execute(d, binary, dst, DST, {"plan.json": json.dumps(spec, sort_keys=True)})


def table_rows(matrix, p):
    for start in range(0, len(masks(p)), 256):
        file = matrix / (p + str(start)) / "dst.jsonl"
        with file.open() as f:
            for m in list(masks(p))[start : start + 256]:
                obs = {}
                for c in promotion(p):
                    row = json.loads(next(f))
                    if row["mask"] != m or c["id"] != row["id"]:
                        raise ValueError("incomplete matrix")
                    obs[row["id"]] = row
                yield m, obs
            if next(f, None) != None:
                raise ValueError("extra records")


def synthesize(p, mode, index):
    tests = [x["id"] for x in train(p, mode)]
    viable = set(index)
    rounds = []
    promoted = []
    while viable:
        candidate = min(viable, key=lambda m: (index[m]["cost"], m.bit_count(), m))
        item = index[candidate]
        record = {
            "mask": candidate,
            "edits": names(candidate),
            "requests": item["cost"],
            "left": len(viable),
        }
        bad = next((c for c in tests if c in item[mode]), None)
        if bad is None:
            rounds.append(record)
            break
        new = {v for v in viable if bad not in index[v][mode]}
        if not new < viable:
            raise ValueError("no progress")
        record.update(case=bad, difference=item[mode][bad], removed=len(viable) - len(new))
        promoted.append(bad)
        viable = new
        rounds.append(record)
    if not viable:
        raise ValueError("no admissible program")
    # Independent exhaustive recount; the optimizer sees no TLA+ costs or targets.
    full = [m for m in index if not index[m][mode]]
    best = min(index[m]["cost"] for m in full)
    if index[candidate]["cost"] != best:
        raise ValueError("search/exhaustive disagreement")
    below = [m for m in index if index[m]["cost"] < best]
    if any(not any(k in index[m][mode] for k in promoted) for m in below):
        raise ValueError("incomplete rejection certificate")
    return dict(
        rounds=rounds,
        mask=candidate,
        cost=best,
        passing=len(full),
        minimal=[m for m in full if index[m]["cost"] == best],
        cheaper_rejected=len(below),
        promoted=promoted,
    )


def select(d, matrix, art):
    art.mkdir(exist_ok=True, parents=True)
    patches = art / "patches"
    patches.mkdir(exist_ok=True)
    result = {
        "keys": KEYS,
        "search_patch": digest(d / "all.patch"),
        "runs": 0,
        "plans": {},
        "mutants": {},
    }
    with (art / "matrix.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "protocol",
                "mask",
                "edits",
                "normal_requests",
                "hits_casp",
                *["first_failure_" + m for m in MODES],
                "extra_failures",
            ]
        )
        for p in PROTOS:
            index = {}
            for m, obs in table_rows(matrix, p):
                result["runs"] += len(obs)
                row = obs[p + "/normal"]
                item = index[m] = dict(cost=row["calls"], stages=counts(row))
                if m == 0 or m.bit_count() == 1 or m == masks(p)[-1]:
                    result["mutants"].setdefault(p, {})[str(m)] = item
                for mode in MODES:
                    errors = {}
                    for c in train(p, mode):
                        if e := judge(c, obs[c["id"]], mode):
                            errors[c["id"]] = e
                    item[mode] = errors
                item["outside"] = [
                    c["id"] for c in challenges(p) if judge(c, obs[c["id"]], "churn", True)
                ]
                w.writerow(
                    [
                        p,
                        m,
                        " ".join(names(m)),
                        row["calls"],
                        "/".join(map(str, counts(row))),
                        *[next(iter(item[k]), "") for k in MODES],
                        " ".join(item["outside"]),
                    ]
                )
            for mode in MODES:
                result["plans"].setdefault(mode, {})[p] = synthesize(p, mode, index)
    for mode, res in result["plans"].items():
        mask = res["sdc"]["mask"] | res["nvme"]["mask"]
        # A single deployable diff for both protocols. Always revalidate the merged result.
        res["mask"] = mask
        res["edits"] = names(mask)
        f = patches / (mode + ".patch")
        f.write_text(edit(d / "orig", mask))
        res["sha256"] = digest(f)
    (art / "search.json").write_text(json.dumps(result, indent=2) + "\n")
    return result
