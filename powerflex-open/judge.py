"""Run only on reviewed local diffs, one invocation at a time per PF_WORK."""

import sys, subprocess as sp, json, argparse, shutil, os
from pathlib import Path
import bench as b


def save(path, v):
    path.write_text(json.dumps(v, indent=2, ensure_ascii=False) + "\n")


def score(r):
    # Separate from the frozen HTTP objective. Per-block unweighted medians.
    dense = [r["256-" + level]["P_us"] for level in ("fatal", "info")]
    controls = [r["1-" + level]["P_us"] for level in ("fatal", "info")]
    if any(x["gain"] < 5 or x["ci"][0] <= 0 for x in dense):
        return "no-dense-win"
    if any(x["gain"] < -5 and x["ci"][1] < 0 for x in controls):
        return "control-regression"
    return "advance"


def judge(patch, dest, full):
    b.init()
    dest.mkdir(parents=True, exist_ok=False)
    p = dest / "proposal.patch"
    shutil.copyfile(patch, p)
    identity = b.sha(p)
    cmd = [
        sys.executable,
        str(b.H / "lab.py"),
        "gate",
        "--work",
        str(b.D),
        "--mode",
        "exact_slots",
        "--deep",
        "--seeds",
        str(5000 if full else 500),
        "--patch",
        str(p),
    ]
    if full:
        cmd += ["--upstream"]
    run = sp.run(cmd, stdout=sp.PIPE, text=True)
    if run.returncode not in (0, 1):
        raise ValueError(run.returncode)
    try:
        v = json.loads(run.stdout[run.stdout.index('{\n  "accepted"') :])
    except ValueError:
        try:
            v = json.loads(run.stdout)
        except ValueError:
            print(run.stdout[-1200:])
            raise
    folder = Path(v.pop("directory"))
    v.update(patch_sha256=identity, lock=b.sha(b.R / "lock.sha256"), gate_exit=run.returncode)
    save(dest / "gate.json", v)
    print(json.dumps(v), flush=True)
    for name in [
        "grpc-summary.json",
        "ordered-summary.json",
        "tlc/proposal.txt",
        "custom/summary.json",
        "grpc-counterexample.json",
        "evidence.json",
    ]:
        q = folder / name
        if q.is_file():
            shutil.copyfile(q, dest / q.name)
    if not v["accepted"]:
        return "reject-correctness"
    if (
        v["grpc"]["waived"]
        or v["grpc"]["ordered"]["differences"]
        or v["grpc"]["rejected"]
        or v["tlc"]["detected"] != "pass"
    ):
        raise ValueError("gate incomplete")
    if full and not v["upstream"]:
        raise ValueError("upstream")
    if v["totals"] != v["baseline"] or v["totals"] != v["conditional_floor"]:
        return "inspect-api"
    for mode in ["confirm", "stream"] if full else ["trial"]:
        r = b.measure(mode, dest / mode, p)
        save(dest / mode / "summary.json", r)
        for k, x in r.items():
            print(k, x, flush=True)
        if mode != "stream":
            s = score(r)
            if s != "advance":
                return s
        else:
            if r["sdc256"]["vol_s"]["ci"][0] <= 0:
                return "no-throughput-win"
            for k in ["nvme1", "sdc1"]:
                x = r[k]["vol_s"]
                if x["gain"] < -5 and x["ci"][1] < 0:
                    return "throughput-regression"
    b.lock()
    if b.sha(p) != identity:
        raise ValueError("patch drift")
    return "review" if full else "advance"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("patch", type=Path)
    ap.add_argument("dest", type=lambda s: Path(s).resolve())
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    decision = judge(a.patch.resolve(), a.dest, a.full)
    save(a.dest / "performance.json", dict(decision=decision))
    print(decision)
    sys.exit(int(decision not in ("advance", "review")))
