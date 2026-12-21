"""Check individual proposals against their prior incumbents, independent
coverage table, replays, external faults, TLC output and final static diffs.
"""

import csv

from agent.climb import agenda
from agent.loop import suite
from agent.rewrite import bit, names
from runner.prepare import digest

from .cases import MODES, PROTOS
from .evidence import read
from .gate import PERMITTED, model_mode
from .shadow import judge

PROFILES = [*MODES, "pool_fault", "exact_slots"]


def require(ok, why):
    if not ok:
        raise ValueError(("climb audit", why))


def check(art, patches, scores):
    traffic = read(art / "wire.json")["original"]
    order = agenda(traffic)
    with (art / "matrix.csv").open() as f:
        matrix = {(r["protocol"], int(r["mask"])): int(r["normal_requests"]) for r in csv.DictReader(f)}
    summaries = {}
    for mode in PROFILES:
        d = art / "climb" / mode
        trials = read(d / "trials.json")
        summary = read(d / "result.json")
        reported_mode = "pool_fault" if mode == "exact_slots" else mode
        plan = suite(reported_mode, 500)
        token = 0
        score = scores["original"]
        for i, (trial, parts) in enumerate(zip(trials, order, strict=True), 1):
            key, weight = parts
            label = f"{i:02d}-{key}"
            check_dir = d / "checks" / label
            v = trial["verdict"]
            sig = (mode, label)
            patch = d / "proposals" / (label + ".patch")
            proposal = token | bit(key)
            require(digest(patch) == v["patch_sha256"] and v["mode"] == mode, sig)
            require(
                (trial["edit"], trial["weight_bytes"], trial["proposal"]) == (key, weight, proposal), sig
            )
            require(v["tested"] == len(plan) and v["seeds"] == 500, sig)
            if v["failures"]:
                record = read(check_dir / "evidence.json")
                require(record["schedule"] == v["schedule"] and v["schedule"] in plan, sig)
                violation = judge(record["schedule"], record["execution"], model_mode(mode), True)
                require(violation == record["violation"] == v["violation"] and violation, sig)
                require(v["totals"] is None and not v["accepted"] and "grpc" not in v, sig)
            else:
                require(
                    v["totals"]
                    == {"nvme": matrix["nvme", proposal], "sdc": matrix["sdc", proposal & 63]},
                    sig,
                )
                g = v["grpc"]
                require(g["tested"] == 37 and g["ordered"]["tested"] == 29, sig)
                require(g["ordered"]["required"] == (mode == "exact_slots"), sig)
                observed = read(check_dir / "ordered-summary.json")
                named = read(check_dir / "grpc-summary.json")
                require(
                    sum(map(len, observed.values())) == 29
                    and sum(row["cases"] for row in named.values()) == 37,
                    sig,
                )
                require(
                    {(p, k): v for p, gp in observed.items() for k, v in gp.items() if v["first"]}
                    == {
                        (item["p"], item["point"]): item["diff"] for item in g["ordered"]["differences"]
                    },
                    sig,
                )
                require(
                    {(p, k): v for p, gp in named.items() for k, v in gp["differences"].items()}
                    == {
                        (item["p"], item["point"]): item["diff"] for item in g["waived"] + g["rejected"]
                    },
                    sig,
                )
                require(all(x["point"] in PERMITTED[mode] for x in g["waived"]), sig)
                blocked = bool(g["rejected"] or (mode == "exact_slots" and g["ordered"]["differences"]))
                require(v["accepted"] != blocked, sig)
                if not blocked:
                    t = v["tlc"]
                    log = (check_dir / "proposal.txt").read_text()
                    require(t["detected"] == "pass" and "No error has been found" in log, sig)
                    require(f"{t['distinct']} distinct states found" in log, sig)
                    require(
                        v["baseline"] == scores["original"]
                        and v["conditional_floor"] == scores.get(mode, scores["original"]),
                        sig,
                    )
            selected = (
                v["accepted"]
                and v["totals"] != score
                and all(v["totals"][p] <= score[p] for p in PROTOS)
            )
            if selected:
                token = proposal
                score = v["totals"]
            require((selected, token, score) == (trial["kept"], trial["retained"], trial["cost"]), sig)
            require((v["decision"] == "keep-for-review") == v["accepted"], sig)
        require(score == scores.get(mode, scores["original"]) == summary["cost"], mode)
        require(
            token == summary["mask"] and names(token) == summary["edits"] and summary["mode"] == mode,
            mode,
        )
        win = d / "winner.patch"
        if mode == "exact_slots":
            require(token == 0 and not win.exists() and summary["winner"] is None, mode)
        else:
            require(digest(win) == summary["winner"] == digest(patches / (mode + ".patch")), mode)
        u = summary["upstream"]
        require(
            u["pass"]
            and u["patch_sha256"] == summary["winner"]
            and u["unit_pass"] == 763
            and u["scenarios"]["passed"] == 842
            and u["steps"]["passed"] == 5994
            and len(u["unit_skips"]) == 3,
            mode,
        )
        keep = sum(t["kept"] for t in trials)
        need_wire = sum("grpc" in t["verdict"] for t in trials)
        require(keep == summary["retained"] and summary["trials"] == len(order), mode)
        require(
            summary["tested"] == len(plan) * len(order)
            and summary["grpc"] == need_wire * 37
            and summary["ordered"] == need_wire * 29
            and summary["tlc"] == keep,
            mode,
        )
        summaries[mode] = summary
    return {
        k: sum(s[k] for s in summaries.values())
        for k in ["trials", "retained", "tested", "grpc", "ordered", "tlc"]
    }
