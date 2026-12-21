"""Optional local agent adapter. The agent reads a task on stdin and returns a complete diff on stdout."""

import argparse, json, subprocess as sp, sys
from pathlib import Path
import bench as b


def read(f):
    return json.loads(f.read_text())


def result(out):
    result = {}
    for name in (
        "gate.json",
        "performance.json",
        "trial/summary.json",
        "evidence.json",
        "grpc-counterexample.json",
    ):
        f = out / name
        if f.is_file():
            result[name] = read(f)
    return result


def prompt(scan, profile, history, leader, last):
    return f"""You are the performance engineer for dell/csi-powerflex. Current directory is the pinned source.
Read production Go code and reason about bottlenecks from the profile and measured feedback. Optimize the actual volume lifecycle. You may choose any algorithm in existing service/*.go production files. Preserve API order and effects, errors including failed reads, retries, CSI fields, mapping and binding, observability and concurrency semantics. Never identify test fixtures, alter tests, bypass checks or use mocks in production. No network, no deployment. Emit a complete unified git diff against the original checkout on stdout, no fences, or STOP. Your prior proposed edits are not applied to the checkout.
Fixed gate is exact_slots. Extra objective is lower NodePublishVolume median latency for SDC with 256 devices at Info and Fatal, preserving single-device performance. Confirmation also checks 64-volume end-to-end gRPC throughput. P_us is microseconds. Gains are percentages, positive is better.
Source of measurement: Linux VM and Dell mocks. Directory size-loglevel -> baseline:
{json.dumps(scan)}
{profile}
Previous feedback (retention is provisional until full tests):
{json.dumps(history, ensure_ascii=False)[-15000:]}
Current provisional leader:
{leader}
Last attempted diff:
{last}
"""


def rank(row):
    if row.get("performance.json", {}).get("decision") != "advance":
        return None
    r = row["trial/summary.json"]
    return min(r["256-" + level]["P_us"]["gain"] for level in ("info", "fatal")), r["1-fatal"]["P_us"][
        "gain"
    ]


def dispatch(command, task, src, d):
    (d / "task.txt").write_text(task)
    run = sp.run(command, cwd=src, input=task, capture_output=True, text=True, timeout=1800)
    (d / "agent.log").write_text(run.stderr)
    run.check_returncode()
    return run.stdout


def loop(root, n, command):
    b.init()
    root.mkdir(parents=True, exist_ok=False)
    for mode in ("scan", "profile"):
        sp.run([sys.executable, b.R / "bench.py", mode, root / mode], check=True)
    scan = read(root / "scan/summary.json")
    profile = (root / "profile/profile.txt").read_text()
    history = []
    leader = None
    best = None
    last = ""

    def check(path, d, full=False):
        args = [sys.executable, b.R / "judge.py", path, d / "test"]
        if full:
            args.append("--full")
        with (d / "judge.log").open("w") as w:
            status = sp.run(args, stdout=w, stderr=sp.STDOUT).returncode
        v = result(d / "test")
        if status and "performance.json" not in v:
            v["error"] = (d / "judge.log").read_text()[-2000:]
            probe = d / "test" / ("confirm" if full else "trial") / "probe.log"
            if probe.exists():
                v["test_log"] = probe.read_text()[-1800:]
        return v

    for i in range(1, n + 1):
        d = root / str(i)
        d.mkdir()
        task = prompt(scan, profile, history, leader.read_text() if leader else "Original", last)
        with b.clean_source(b.D) as src:
            last = dispatch(command, task, src, d)
        b.lock()
        if last.strip() == "STOP":
            break
        patch = d / "attempt.patch"
        patch.write_text(last)
        row = check(patch, d)
        score = rank(row)
        if score is not None and (best is None or score > best):
            best = score
            leader = patch
        row.update(round=i, leader=str(leader.relative_to(root)) if leader else None)
        history.append(row)
        (root / "history.json").write_text(json.dumps(history, indent=2))
        print(i, row.get("performance.json"), row["leader"], flush=True)
    if leader:
        d = root / "final"
        d.mkdir()
        final = check(leader, d, True)
        (d / "result.json").write_text(json.dumps(final, indent=2))
        if final.get("performance.json", {}).get("decision") == "review":
            (root / "review.patch").write_bytes(leader.read_bytes())
            return
    raise SystemExit("no patch promoted")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("root", type=lambda s: Path(s).resolve())
    a.add_argument("--rounds", type=int, default=3)
    if "--" not in sys.argv:
        a.error("use -- followed by a trusted local agent adapter and its arguments")
    j = sys.argv.index("--")
    args = a.parse_args(sys.argv[1:j])
    if not sys.argv[j + 1 :] or args.rounds < 1:
        a.error("adapter and positive budget required")
    loop(args.root, args.rounds, sys.argv[j + 1 :])
