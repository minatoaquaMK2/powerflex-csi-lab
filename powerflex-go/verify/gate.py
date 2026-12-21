"""Single-proposal command for a coding agent. Operate on reviewed diffs only."""

import gzip
import json
import re
import subprocess as sp
import tempfile
from pathlib import Path

from agent.loop import fast_gate, origin
from runner.build import batch, compile_test, execute
from runner.prepare import ROOT, digest

from . import cases, formal, ordered, replay_model, rpc
from .evaluate import pack, save
from .shadow import counts, judge, oracle

PERMITTED = {
    "guarded": {"C.poolName", "C.check", "A.byName", "A.publisher", "S.connect", "tail101"},
    "late_gate": {"C.poolName", "C.check", "A.byName", "A.publisher", "S.connect"},
    "churn": {"C.poolName", "A.byName"},
    "pool_fault": {"A.byName"},
    "exact_slots": set(),
}


def verify_patch(d, patch):
    if not patch.is_file():
        raise ValueError("no such patch: " + str(patch))
    spec = sp.check_output(["git", "apply", "--numstat", str(patch)], text=True, cwd=d / "orig")
    paths = [x.split("\t")[-1] for x in spec.splitlines()]
    if not paths or not all(
        re.fullmatch(r"service/[A-Za-z0-9_]+\.go", p)
        and not p.endswith("_test.go")
        and (d / "orig" / p).is_file()
        for p in paths
    ):
        raise ValueError("expected changes to existing service Go sources only")
    sp.run(["git", "apply", "--check", str(patch)], check=True, cwd=d / "orig")


def scratch(d, label):
    return Path(tempfile.mkdtemp(prefix=label + "-", dir=d))


def model_mode(mode):
    return "churn" if mode in ("pool_fault", "exact_slots") else mode


def shadow_gate(d, folder, patch, mode):
    measured = list(map(json.loads, (folder / "wire/wire.jsonl").read_text().splitlines()))
    wire = {x["protocol"]: {**x, "calls": x["sdk"]} for x in measured}
    art = ROOT / "results"
    base = json.loads((art / "wire.json").read_text())["original"]
    tasks = rpc.schedule(base, wire)
    b = compile_test(d, "gate-grpc", patch, shadow=True)
    dest = execute(
        d,
        b,
        folder / "grpc",
        '"$PF_IN/service.test" -test.run "^TestPFShadow$" -test.v >"$PF_OUT/trace.log" 2>&1',
        {"scenarios.json": json.dumps(tasks)},
    )
    original = json.loads(gzip.decompress((art / "rpc.json.gz").read_bytes()))["original"]
    rows = {p: {} for p in cases.PROTOS}
    for ev, r in zip(tasks, map(json.loads, (dest / "rpc.jsonl").read_text().splitlines()), strict=True):
        if (ev["Name"], ev["P"]) != (r["case"], r["protocol"]):
            raise ValueError("case order")
        rows[r["protocol"]][r["case"]] = r
    data = {"original": original, "proposed": rows}
    report = rpc.summarize(art, data, {"proposed": wire})["proposed"]
    save(folder / "grpc-summary.json", report)
    bad = []
    waived = []
    for p in cases.PROTOS:
        for k, diff in report[p]["differences"].items():
            # A waiver is narrow. Only omission of a permitted site can
            # explain a difference. A retained RPC must still agree.
            record = dict(p=p, point=k, diff=diff)
            if k in PERMITTED[mode] and not rows[p][k]["injected"]:
                waived.append(record)
            else:
                bad.append(record)
    if bad:
        save(
            folder / "grpc-counterexample.json",
            {key: rec[bad[0]["p"]][bad[0]["point"]] for key, rec in data.items()},
        )
    # Independently replay identical HTTP rules. These traces stress behavior
    # outside snapshot-based contracts. Under exact_slots they are mandatory.
    ref = json.loads(gzip.decompress((art / "ordered.json.gz").read_bytes()))
    rules = ordered.plans(original)
    if ref["rules"] != rules:
        raise ValueError("gateway rule drift")
    nth = ordered.run_binary(d, folder / "ordered", b, rules)
    summary = ordered.analyze(rules, ref["executions"]["original"], nth)
    save(folder / "ordered-summary.json", summary)
    changed = [
        dict(p=p, point=k, diff=v) for p, rows in summary.items() for k, v in rows.items() if v["first"]
    ]
    return dict(
        tested=len(tasks),
        rejected=bad,
        waived=waived,
        ordered=dict(tested=len(rules), required=mode == "exact_slots", differences=changed),
    )


def check_snapshots(folder, mode, jar):
    from agent.loop import suite

    verdict = json.loads((folder / "verdict.json").read_text())
    plan = suite(mode, verdict["seeds"])
    rows = (folder / "cases/dst.jsonl").read_text().splitlines()
    uniq = set()
    for c, line in zip(plan, rows, strict=True):
        r = json.loads(line)
        for snap in replay_model.snapshots(c, r, model_mode(mode)):
            uniq.add(pack(snap))
    t = folder / "observations.json"
    t.write_bytes(b"[" + b",\n".join(sorted(uniq)) + b"]\n")
    _, check = formal.check(
        jar, folder, "GoSnapshots", "proposal", replay_model.INV, files={"observations.json": t}
    )
    if check["distinct"] != len(uniq):
        raise ValueError("projection count")
    return check


def gate(args):
    d = args.work
    patch = args.patch
    mode = args.mode
    verify_patch(d, patch)
    folder = scratch(d, "proposal")
    ref = origin(d)
    profile = "pool_fault" if mode == "exact_slots" else mode
    v = fast_gate(d, folder, patch, profile, n=args.seeds)
    v.update(directory=str(folder), mode=mode, seeds=args.seeds)
    save(folder / "verdict.json", v)
    if v["accepted"] and (args.deep or mode == "exact_slots"):
        v["grpc"] = shadow_gate(d, folder, patch, mode)
        if v["grpc"]["rejected"]:
            v.update(accepted=False, violation=["gateway", v["grpc"]["rejected"][0]])
        elif mode == "exact_slots" and v["grpc"]["ordered"]["differences"]:
            v.update(
                accepted=False, violation=["gateway-ordinal", v["grpc"]["ordered"]["differences"][0]]
            )
    if v["accepted"] and args.deep:
        v["tlc"] = check_snapshots(folder, profile, args.jar)
    if v["accepted"] and args.upstream:
        from .upstream import suite

        u = suite(d, folder, "custom", 0, patch)
        v["upstream"] = u["pass"]
        if not u["pass"]:
            v.update(accepted=False, violation=["upstream", u["status"]])
    v["decision"] = "reject"
    if v["accepted"]:
        orig = {p: x["sdk"] for p, x in ref.items()}
        v["baseline"] = orig
        if mode in cases.MODES:
            record = json.loads((ROOT / "results/lower.json").read_text())[mode]
            lower = {p: r["lower"] for p, r in record.items()}
        else:
            record = json.loads((ROOT / "results/feedback-bound.json").read_text())[mode]
            lower = {p: r["requests"] for p, r in record.items()}
        v["conditional_floor"] = lower
        if any(v["totals"][p] < lower[p] for p in orig):
            v.update(
                accepted=False,
                violation=["inspect-below-bound", "review interface, effects and timing assumptions"],
            )
        elif any(v["totals"][p] > orig[p] for p in orig) or v["totals"] == orig:
            v["decision"] = "no-improvement"
        else:
            v["decision"] = "keep-for-review"
    save(folder / "verdict.json", v)
    print(json.dumps(v, indent=2, ensure_ascii=False))
    return 0 if v["decision"] == "keep-for-review" else 1


def replay_case(args):
    d = args.work
    p = args.protocol
    folder = scratch(d, "replay")
    mode = model_mode(args.mode)
    patch = args.patch
    if args.baseline and patch:
        raise ValueError("choose either --patch or --baseline")
    if args.trial is not None:
        trials = json.loads((ROOT / "results/online.json").read_text())
        if not 1 <= args.trial <= len(trials):
            raise ValueError("trial index")
        trial = trials[args.trial - 1]
        mode = "churn"
        case = trial.get("schedule", cases.case(p, "normal"))
        if not args.baseline and not patch:
            patch = ROOT / "results/online/proposals" / f"{args.trial:02d}-{trial['edit']}.patch"
            if digest(patch) != trial["patch_sha256"]:
                raise ValueError("proposal drift")
    else:
        if args.seed is not None:
            if args.mode == "pool_fault" and 950000 <= args.seed < 955000:
                from agent.feedback import extra_cases

                case = extra_cases(p, args.seed - 949999)[-1]
            else:
                case = cases.seed(p, mode, args.seed)
        else:
            name = args.case or "normal"
            plans = cases.promotion(p) + cases.grid(p, mode)
            case = next((c for c in plans if c["id"] == p + "/" + name), None)
            if case is None:
                raise ValueError("case must be a defined schedule in verify/cases.py")
        if not args.baseline and not patch and args.mode != "exact_slots":
            patch = ROOT / "patches" / (args.mode + ".patch")
    if patch:
        verify_patch(d, patch)
    binary = compile_test(d, "single", patch, dst=True)
    row = batch(d, binary, folder / "result", [case], keep=True)[0]
    diff = judge(case, row, mode, True)
    result = dict(
        case=case,
        patch=patch.name if patch else "original",
        expected=oracle(case),
        vector=counts(row),
        actual=row,
        violation=diff,
    )
    save(folder / "replay.json", result)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(bool(diff))
