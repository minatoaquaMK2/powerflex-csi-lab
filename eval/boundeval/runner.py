"""Run on trusted source only. This process boundary is not a sandbox."""

import contextlib
import gzip
import hashlib
import importlib
import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess as sp
import sys
import tarfile
import tempfile
from pathlib import Path

from .model import compact, diagnostics, evaluate, require, solve, verify
from .rewrite import locate, propose

BASE = Path(__file__).resolve().parents[1]
ENV = dict(
    os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"
)
ENV.pop("PYTHONPATH", None)
SEED = 240122
COUNT = 1500


def hashfile(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def save(p, v):
    if p.suffix == ".gz":
        p.write_bytes(gzip.compress(compact(v).encode(), mtime=0))
    else:
        p.write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n")


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes())


def lock(name):
    # Ignore unrelated cases so adding a fourth repository preserves old runs.
    case = importlib.import_module("cases." + name)
    files = [
        p
        for p in BASE.rglob("*")
        if p.is_file()
        and (
            p.relative_to(BASE).parts[0] in ("boundeval", "formal")
            or p == BASE / "cases" / (name + ".py")
            or p == BASE / "cases/__init__.py"
            or p == BASE / "fixtures" / (case.repo + ".tar.gz")
        )
        and "__pycache__" not in p.parts
    ]
    hashes = {str(f.relative_to(BASE)): hashfile(f) for f in sorted(files)}
    hashes["revision"] = read(BASE / "fixtures/commits.json")[case.repo]["commit"]
    return hashes


def extract(case, folder):
    with tarfile.open(BASE / "fixtures" / (case.repo + ".tar.gz")) as t:
        require(
            t.pax_headers["comment"] == read(BASE / "fixtures/commits.json")[case.repo]["commit"],
            "source revision",
        )
        t.extractall(folder, filter="data")


def apply(src, case, p):
    args = ["git", "apply"]
    env = dict(ENV, GIT_CEILING_DIRECTORIES=str(src.parent))
    paths = sp.check_output([*args, "--numstat", p], text=True, cwd=src, env=env).splitlines()
    require(
        len(paths) == 1 and paths[0].split("\t")[-1] == case.source,
        "diff must change just the declared module",
    )
    sp.run([*args, "--check", p], cwd=src, env=env, check=True)
    sp.run([*args, p], cwd=src, env=env, check=True)


def cmd(name, phase, *args):
    return [sys.executable, BASE / "boundeval/worker.py", name, phase, *map(str, args)]


def worker(src, name, phase, *args):
    proc = sp.run(cmd(name, phase, *args), cwd=src, env=ENV, capture_output=True, text=True, timeout=60)
    if proc.returncode:
        raise RuntimeError(
            proc.stderr[-1200:].replace(str(src), "<source>").replace(str(BASE), "<eval>")
        )
    return json.loads(proc.stdout)


def upstream(src, case):
    p = sp.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "--disable-warnings",
            case.test,
        ],
        cwd=src,
        env=ENV,
        text=True,
        stdout=sp.PIPE,
        stderr=sp.STDOUT,
        timeout=180,
    )
    m = re.search(r"(\d+) passed", p.stdout)
    if p.returncode or not m:
        raise RuntimeError(p.stdout[-1200:].replace(str(src), "<source>"))
    return int(m[1])


def assess(name, case, src, s, low, out):
    rows = worker(src, name, "trace")
    save(out / "traces.json.gz", rows)
    result = evaluate(s, rows)
    if result["valid"]:
        require(
            result["total"] >= low["total"] and result["worst"] >= low["worst"],
            "below proven floor: inspect API model",
        )
        result["profile"] = diagnostics(s, rows)
        counter = worker(src, name, "holdout", SEED, COUNT)
        if counter is not None:
            result.update(valid=False, counterexample=counter)
        else:
            result["holdout"] = COUNT
            result["upstream"] = upstream(src, case)
    return result


def summarize(raw):
    data = {}
    for k, cell in raw.items():
        pairs = cell["pairs"]
        require(len(pairs) == 24 and all(a > 0 and b > 0 for a, b in pairs), "incomplete clock")
        med = statistics.median
        gains = [100 * (1 - b / a) for a, b in pairs]
        rng = random.Random(9123)
        boot = sorted(med(rng.choices(gains, k=len(gains))) for _ in range(5000))
        data[k] = dict(
            before_ns=round(med(a for a, b in pairs) / cell["calls"], 1),
            after_ns=round(med(b for a, b in pairs) / cell["calls"], 1),
            saving_pct=round(med(gains), 2),
            ci95=[round(boot[j], 2) for j in (125, 4874)],
        )
    return data


def bench(name, a, b, out):
    raw = {}
    with contextlib.ExitStack() as stack:
        ps = [
            stack.enter_context(
                sp.Popen(cmd(name, "bench"), cwd=d, env=ENV, text=True, stdin=sp.PIPE, stdout=sp.PIPE)
            )
            for d in (a, b)
        ]
        keys = [json.loads(p.stdout.readline()) for p in ps]
        require(keys[0] and keys[0] == keys[1], "workloads differ")

        def sample(arm, k, n):
            p = ps[arm]
            p.stdin.write(json.dumps([k, n]) + "\n")
            p.stdin.flush()
            return int(p.stdout.readline())

        for k in keys[0]:
            n = 1
            while sample(0, k, n) < 8_000_000 and n < 65536:
                n *= 2
            for _ in range(3):
                for j in [0, 1]:
                    sample(j, k, n)
            pairs = []
            for i in range(24):
                pair = [0, 0]
                for j in [0, 1] if i % 2 == 0 else [1, 0]:
                    pair[j] = sample(j, k, n)
                pairs.append(pair)
            raw[k] = dict(calls=n, pairs=pairs)
        for p in ps:
            p.stdin.close()
        for p in ps:
            require(p.wait(timeout=10) == 0, "benchmark process")
    save(out / "clock.json", raw)
    return summarize(raw)


def grade(scores):
    values = list(scores.values())
    if any(t["saving_pct"] < -10 and t["ci95"][1] < 0 for t in values):
        return "control-regression"
    if not any(t["saving_pct"] >= 5 and t["ci95"][0] > 0 for t in values):
        return "no-timing-win"
    return "review"


def run(name, dest, *, agent=None, rounds=4, supplied=None, tlc=False, goal="probes"):
    require(name.isidentifier(), "invalid case")
    case = importlib.import_module("cases." + name)
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=False)
    manifest = lock(name)
    save(dest / "lock.json", manifest)
    s = case.spec()
    proof = solve(s)
    low = verify(s, proof)
    save(dest / "contract.json.gz", s)
    save(dest / "proof.json.gz", proof)
    if tlc:
        from .formal import check

        check(dest)
    report = dict(
        goal=goal,
        tlc=tlc,
        case=name,
        repo=case.repo,
        source=case.source,
        target=case.target,
        revision=read(BASE / "fixtures/commits.json")[case.repo]["commit"],
        python=platform.python_version(),
        platform=platform.system() + "-" + platform.machine(),
        worlds=len(s["worlds"]),
        proof_nodes=len(proof),
        lower=low,
        seed=SEED,
        proposer="external" if agent else "diff" if supplied else "AST",
        trials=[],
    )

    def record():
        require(lock(name) == manifest, "frozen inputs changed")
        save(dest / "report.json", report)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        a = root / "original"
        extract(case, a)
        raw = (a / case.source).read_text()
        fn = locate(raw, case.target)
        report.update(source_sha256=hashfile(a / case.source), lines=[fn.lineno, fn.end_lineno])
        baseline = assess(name, case, a, s, low, dest)
        report.update(baseline=baseline, decision="no-witness")
        record()
        require(baseline["valid"], "baseline violates business contract")
        print(name, "floor", low, "baseline", baseline, flush=True)
        if (
            goal == "probes"
            and not supplied
            and not agent
            and baseline["total"] == low["total"]
            and baseline["worst"] == low["worst"]
        ):
            report.update(decision="saturated", best="original")
            record()
            return report
        report.update(decision="no-improvement", best="original")
        best = (baseline["total"], baseline["worst"])
        best_time = 0
        stream = propose(raw, case.target, case.source, baseline["profile"])
        for i in range(1, rounds + 1):
            if supplied:
                if i > 1:
                    break
                patch, label = Path(supplied).read_text(), "diff"
            elif agent:
                with tempfile.TemporaryDirectory() as scratch:
                    extract(case, Path(scratch))
                    task = dict(
                        instruction="Read the original source in cwd. Emit a complete git diff against the original, or STOP. Preserve observable semantics, faults and effects. No benchmark or fixture detection. Modify only the declared module. For goal=probes, lower mean or worst cost. For goal=time, either may stay equal. Never worsen either. Timing controls must pass.",
                        report=report,
                        previous=[
                            (dest / f"r{t['round']}" / "proposal.patch").read_text()
                            for t in report["trials"]
                        ],
                        contract=s,
                    )
                    proc = sp.run(
                        agent,
                        cwd=scratch,
                        input=compact(task),
                        text=True,
                        capture_output=True,
                        check=True,
                        timeout=900,
                    )
                    patch = proc.stdout
                    if patch.strip() == "STOP":
                        break
                    label = "external"
            else:
                try:
                    proposal = stream.send(report["trials"][-1] if report["trials"] else None)
                except StopIteration:
                    proposal = None
                if proposal is None:
                    break
                label, patch = proposal
            b = root / f"src{i}"
            extract(case, b)
            d = dest / f"r{i}"
            d.mkdir()
            p = d / "proposal.patch"
            p.write_text(patch)
            trial = dict(round=i, rule=label, patch_sha256=hashfile(p))
            report["trials"].append(trial)
            try:
                apply(b, case, p)
                cand = assess(name, case, b, s, low, d)
                trial["observed"] = cand
                if not cand["valid"]:
                    decision = "reject-contract"
                elif cand["upstream"] != baseline["upstream"]:
                    decision = "reject-tests"
                elif (
                    cand["total"] > best[0]
                    or cand["worst"] > best[1]
                    or (goal == "probes" and cand["total"] == best[0] and cand["worst"] == best[1])
                ):
                    decision = "no-probe-win"
                else:
                    timing = bench(name, a, b, d)
                    trial["timing"] = timing
                    decision = grade(timing)
                    gain = min(t["saving_pct"] for t in timing.values())
                    if (
                        goal == "time"
                        and decision == "review"
                        and report["best"] != "original"
                        and gain <= best_time
                    ):
                        decision = "no-timing-progress"
                    if decision == "review":
                        best_time = gain
                        best = cand["total"], cand["worst"]
                        report.update(best=d.name, decision="review")

                trial["decision"] = decision
            except (RuntimeError, sp.SubprocessError, SyntaxError, ValueError) as ex:
                trial.update(
                    decision="reject-build-or-test",
                    error=str(ex).replace(str(root), "<tmp>").replace(str(dest), "<results>"),
                )
            record()
            print(label, trial, flush=True)
            if goal == "probes" and best == (low["total"], low["worst"]):
                break
        require(hashfile(a / case.source) == report["source_sha256"], "baseline drift")
        record()
        if report["best"] != "original":
            winner = dest / report["best"] / "proposal.patch"
            require(
                hashfile(winner) == report["trials"][int(report["best"][1:]) - 1]["patch_sha256"],
                "winner drift",
            )
            shutil.copyfile(winner, dest / "review.patch")
    return report
