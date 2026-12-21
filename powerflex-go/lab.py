#!/usr/bin/env python3
"""PowerFlex CSI experiment entry point. Run without Python -O."""

import argparse
import json
import os
import shutil
import subprocess as sp
import sys
from pathlib import Path

from agent import feedback, loop, search
from runner.prepare import PIN, ROOT, digest, prep, run
from telemetry import bench
from verify import (
    actors,
    edge,
    evaluate,
    evidence,
    formal,
    ordinal,
    replay_model,
    rpc,
    warm,
)
from verify.cases import MODES, PROTOS

TOOL = {
    "1.8.0": "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7",
    "1.7.4": "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88",
}
MODES_ALL = [*MODES, "pool_fault", "exact_slots"]


def jar_check(path, version="1.8.0"):
    if not path or not path.is_file() or digest(path) != TOOL[version]:
        raise ValueError("Supply the pinned TLA+ Tools " + version + " jar, SHA-256 " + TOOL[version])
    return path.resolve()


def setup_environment(d):
    os.environ.update(GOTOOLCHAIN="go1.27.5", GOWORK="off", GOFLAGS="", GIT_TERMINAL_PROMPT="0")
    os.environ.setdefault("GOMAXPROCS", "4")
    d.mkdir(parents=True, exist_ok=True)
    root = run("go", "env", "GOROOT", cwd=d, capture=True)
    os.environ["PATH"] = str(Path(root) / "bin") + os.pathsep + os.environ["PATH"]
    loop.check_frozen()


def prep_if_missing(d):
    if not (d / "build/provenance.json").is_file():
        prep(d)
    if run("git", "rev-parse", "HEAD", cwd=d / "orig", capture=True) != PIN or run(
        "git", "status", "--porcelain", cwd=d / "orig", capture=True
    ):
        raise ValueError("Use a fresh lab directory with the pinned pristine source")


def legacy(jar, art):
    old = art / "tlc-old"
    old.mkdir(exist_ok=True)
    shutil.copyfile(art / "wire.json", old / "wire.json")
    formal.policies(jar_check(jar, "1.7.4"), old, {})
    if (art / "lower.json").read_bytes() != (old / "lower.json").read_bytes():
        raise ValueError("old vs new TLC witness disagreement")


def experiment(args):
    d = args.work
    art = d / "final"
    jar = jar_check(args.jar)
    for folder in ("online", "matrix", "wire", "final", "validation", "ablate", "benchmark", "rpc"):
        if (d / folder).exists():
            raise ValueError("Use a fresh run path. Found " + str(d / folder))
    prep_if_missing(d)
    art.mkdir()
    if args.proto_python:
        desc = sp.check_output([args.proto_python, ROOT / "runner/proto_check.py", d])
        evaluate.save(art / "descriptor.json", json.loads(desc))
    print("[1] Fresh static patches. Costs visible only after the fast contract passes.", flush=True)
    loop.climb(d, art)
    print("[2] Independent finite search and static materialization.", flush=True)
    search.collect(d, d / "matrix")
    search.select(d, d / "matrix", art)
    evidence.table(d, art, d / "matrix")
    evidence.online(d, art)
    print("[3] Dell handlers, seeded DST and the first feedback revision.", flush=True)
    evaluate.build_fixed(d, art)
    evaluate.validate(d, art, n=100 if args.quick else 10000)
    feedback.verify(d, art, n=100 if args.quick else 5000)
    edge.probe(d, art)
    print("[4] gRPC, warm-cache stream, two-controller schedules.", flush=True)
    rpc.run(d, art)
    warm.run(d, art)
    actors.run(d, art)
    print("[5] TLC, negative controls and measured lower bounds.", flush=True)
    formal.policies(jar, art, {})
    formal.expanded(jar, art)
    replay_model.check_records(jar, d, art)
    actors.model(jar, art)
    ordinal.model(jar, art)
    if args.legacy_jar:
        legacy(args.legacy_jar, art)
    if not args.quick:
        print("[6] Unmodified upstream suites, sibling packages, driver build.", flush=True)
        evidence.upstream(d, art)
        from verify import packages

        siblings = packages.extra(d, art)
        if not all(x["ok"] for r in siblings.values() for x in r["packages"].values()):
            raise RuntimeError("offline package failure")
    if args.race:
        from runner.race import run_race

        run_race(d, art)
    print("[7] Wall clock benchmark. Keep measured latency separate from virtual time.", flush=True)
    bench.run(d, art, blocks=3 if args.quick else 20, reps=2 if args.quick else 6)
    evidence.encoding(d, art)
    print("Verified run at", art, flush=True)


def work_parser(sub, name, help):
    p = sub.add_parser(name, help=help)
    p.add_argument(
        "--work", required=True, type=Path, help="scratch directory, separate from this package"
    )
    return p


def with_jar(p):
    p.add_argument(
        "--jar", type=Path, default=os.environ.get("TLA_JAR"), help="path to tla2tools.jar 1.8.0"
    )


def main():
    if not __debug__:
        raise SystemExit("Assertions required, remove -O")
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="offline audit, Python standard library only")
    a.add_argument(
        "--quick",
        action="store_true",
        help="check bundle hashes, counters and gates, skip full trace replay",
    )
    a.add_argument("--results", type=Path, help="fresh experiment's final directory")
    m = sub.add_parser("models", help="rerun TLC on shipped observations without building Go")
    with_jar(m)
    m.add_argument("--work", required=True, type=Path)
    m.add_argument("--legacy-jar", type=Path)
    work_parser(sub, "prepare", "fetch the pinned Git revision and verify modules")
    work_parser(sub, "extract", "unpack offline source snapshots and check all four static patches")
    work_parser(sub, "scale", "benchmark only ControllerPublishVolume with larger synthetic host lists")
    work_parser(sub, "stream", "time 64 new volumes per batch through a persistent CSI gRPC connection")
    work_parser(
        sub, "ordered", "replay identical per-method GET ordinal faults against six static builds"
    )
    c = work_parser(
        sub, "climb", "generate and deeply test ten successive static patches under a selected contract"
    )
    with_jar(c)
    c.add_argument("--mode", choices=[*MODES_ALL, "all"], default="churn")
    c.add_argument(
        "--upstream",
        action="store_true",
        help="also run the original service suites on each final selection",
    )
    with_jar(
        work_parser(
            sub, "direct", "strict replay, then test a local CPU optimization with no GET reduction"
        )
    )
    e = work_parser(
        sub, "experiment", "reproduce the optimization, correctness and performance experiment"
    )
    with_jar(e)
    e.add_argument(
        "--quick",
        action="store_true",
        help="retain all 1,088 masks, reduce validation seeds, skip large upstream suites, shorter benchmark",
    )
    e.add_argument("--race", action="store_true", help="also run the Go race detector")
    e.add_argument("--legacy-jar", type=Path, help="also compare the three original bounds with 1.7.4")
    e.add_argument(
        "--proto-python", type=Path, help="optional Python interpreter with grpcio-tools installed"
    )
    for name in ("gate", "replay"):
        p = work_parser(
            sub,
            name,
            "test a prepared Go patch" if name == "gate" else "rebuild and replay one schedule",
        )
        p.add_argument("--mode", choices=MODES_ALL, default="churn")
        p.add_argument("--patch", type=Path, help="trusted unified diff for service/*.go")
        if name == "gate":
            p.add_argument("--seeds", type=int, default=500, help="extra seeded cases per protocol")
            p.add_argument(
                "--upstream", action="store_true", help="also run both unmodified service suites"
            )
            p.add_argument(
                "--deep",
                action="store_true",
                help="also check gRPC faults and run TLC on actual steps, requires --jar",
            )
            with_jar(p)
        else:
            p.add_argument("--protocol", choices=PROTOS, default="nvme")
            group = p.add_mutually_exclusive_group()
            group.add_argument(
                "--case", help="a named case (normal, rehost, rotate, exhaust, outside-rename, ...)"
            )
            group.add_argument("--seed", type=int)
            group.add_argument(
                "--trial",
                type=int,
                help="1-based online rejection, uses the exact saved proposal and schedule",
            )
            p.add_argument("--baseline", action="store_true", help="run the unmodified service")
    args = cli.parse_args()
    if args.cmd == "audit":
        from verify.audit import audit

        result = audit(args.results.resolve() if args.results else ROOT / "results", args.quick)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    args.work = args.work.resolve()
    d = args.work
    if d == ROOT or ROOT in d.parents:
        raise ValueError("Keep scratch work outside the delivered package")
    if args.cmd == "models":
        from verify.audit import replay

        replay(jar_check(args.jar), d, args.legacy_jar)
        return 0
    if args.cmd == "extract":
        from runner.snapshot import extract

        extract(d)
        return 0
    setup_environment(d)
    if args.cmd == "prepare":
        print(prep(d))
        return 0
    if args.cmd == "experiment":
        experiment(args)
        return 0
    prep_if_missing(d)
    if args.cmd == "stream":
        from telemetry import stream

        stream.run(d)
        return 0
    if args.cmd == "climb":
        from agent import climb

        jar = jar_check(args.jar)
        for mode in MODES_ALL if args.mode == "all" else [args.mode]:
            climb.run(d, mode, jar, args.upstream)
        return 0
    if args.cmd == "ordered":
        from verify import ordered

        ordered.run(d)
        return 0
    if args.cmd == "direct":
        from agent import direct

        direct.check(d, d / "cpu-results", jar_check(args.jar))
        return 0
    if args.cmd == "scale":
        from telemetry import scale

        dest = d / "scaling-results"
        if (d / "scale").exists() or dest.exists():
            raise ValueError("use a fresh scratch directory")
        (dest / "patches").mkdir(parents=True)
        shutil.copyfile(ROOT / "patches/pool_fault.patch", dest / "patches/pool_fault.patch")
        print(json.dumps(scale.run(d, dest), indent=2))
        return 0
    from verify.gate import gate, replay_case

    if args.patch:
        args.patch = args.patch.resolve()
    if args.cmd == "replay":
        return replay_case(args)
    if args.seeds < 0 or not args.patch:
        cli.error("gate requires --patch and a nonnegative --seeds")
    if args.deep:
        args.jar = jar_check(args.jar)
    return gate(args)


if __name__ == "__main__":
    sys.exit(main())
