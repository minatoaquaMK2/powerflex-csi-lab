"""Collect reproducible machine evidence, without embedding host logs or binaries."""

import csv
import gzip
import hashlib
import json
import re
import shutil

from agent.loop import check_frozen
from agent.rewrite import KEYS, bit, edit
from runner.build import execute
from runner.prepare import PIN, digest

from .cases import MODES
from .evaluate import save
from .upstream import ablations, suite, summary


def read(path):
    return json.loads(path.read_bytes())


def match(text, sha):
    if hashlib.sha256(text.encode()).hexdigest() != sha:
        raise ValueError("generated source differs from measured patch")


def upstream(d, art, collect=True):
    if collect:
        ablations(d, d / "ablate")
        plans = read(art / "search.json")["plans"]
        for name in MODES:
            result = suite(
                d, d / "winners", name, plans[name]["mask"], art / "patches" / (name + ".patch")
            )
            if not result["pass"]:
                raise RuntimeError(name + " failed upstream")
    result = {}
    logs = {}
    for tag in ["original", *KEYS, "delete-all", *MODES]:
        folder = d / ("winners" if tag in MODES else "ablate") / tag
        if (d / "rerun" / tag / "summary.json").is_file():
            folder = d / "rerun" / tag
        meta = read(folder / "summary.json")
        if tag != "original":
            match(edit(d / "orig", meta["mask"]), meta["patch_sha256"])
        actual = summary(folder)
        if any(meta[k] != v for k, v in actual.items()):
            raise ValueError(("raw summary mismatch", tag))
        meta["unit_aborted"] = meta["status"][1] > 1
        tests = [
            line
            for line in (folder / "unit.log").read_text(errors="replace").splitlines()
            if line.startswith(("--- PASS: ", "--- SKIP: ", "--- FAIL: ", "panic: "))
        ]
        tests = [re.sub(r" \([0-9.]+s\)$", "", x) for x in tests]
        logs[tag] = tests
        meta["unit_panic"] = next((x for x in tests if x.startswith("panic: ")), None)
        result[tag] = meta
    info = read(art / "feedback.json")
    # Validate identity before reusing the already completed identical build.
    key = next(k for k in KEYS if result[k]["patch_sha256"] == info["sha256"])
    result["pool_fault"] = {**result[key], "name": "pool_fault", "shared_run": key}
    for tag in ["original", *MODES, "pool_fault"]:
        if not result[tag]["pass"]:
            raise ValueError(("upstream regression", tag))
        if tag != "original" and result[tag]["patch_sha256"] != digest(
            art / "patches" / (tag + ".patch")
        ):
            raise ValueError(("upstream diff drift", tag))
    (art / "upstream-tests.json.gz").write_bytes(
        gzip.compress(json.dumps(logs, sort_keys=True).encode(), mtime=0)
    )
    with (art / "matrix.csv").open() as f:
        rows = list(csv.DictReader(f))
    for key in KEYS:
        row = next(r for r in rows if r["protocol"] == "nvme" and int(r["mask"]) == bit(key))
        result[key]["first_churn_failure"] = row["first_failure_churn"]
    save(art / "upstream.json", result)
    return result


def online(d, art):
    data = read(art / "online.json")
    best = edit(d / "orig", data[-1]["retained"])
    if best != (art / "patches/churn.patch").read_text():
        raise ValueError("independent search disagreement")
    (art / "online/winner.patch").write_text(best)
    dest = art / "online" / "proposals"
    dest.mkdir(exist_ok=True, parents=True)
    for i, case in enumerate(data):
        patch = d / "online" / str(i) / "trial.patch"
        if digest(patch) != case["patch_sha256"]:
            raise ValueError("proposal mismatch")
        name = f"{i + 1:02d}-{case['edit']}.patch"
        shutil.copyfile(patch, dest / name)


def table(d, art, matrix):
    check_frozen()
    record = read(art / "search.json")
    if digest(d / "all.patch") != record["search_patch"]:
        raise ValueError("program drift")
    shutil.copyfile(d / "all.patch", art / "search-program.patch")
    paths = sorted(matrix.glob("*/dst.jsonl"))
    raw = art / "search-rows"
    raw.mkdir(exist_ok=True)
    n = 0
    for path in paths:
        data = path.read_bytes()
        (raw / (path.parent.name + ".jsonl.gz")).write_bytes(
            gzip.compress(data, compresslevel=5, mtime=0)
        )
        n += data.count(b"\n")
    if n != record["runs"]:
        raise ValueError("missing search executions")
    meta = read(d / "build/provenance.json")
    if meta["pin"] != PIN:
        raise ValueError("source pin")
    save(art / "provenance.json", meta)


def encoding(d, art, collect=True):
    if collect:
        execute(
            d,
            d / "bin/bench-original.test",
            d / "encoding",
            '"$PF_IN/service.test" -test.v -test.run "^TestPFEmptyMappingEncoding$" >"$PF_OUT/enc.log" 2>&1',
        )
    lines = (d / "encoding/enc.log").read_text().splitlines()
    keep = [s for s in lines if "cold=" in s or s.startswith(("=== RUN", "--- PASS", "PASS"))]
    if not any("cold=null, warmed=[]" in s for s in keep) or "PASS" not in keep:
        raise ValueError("byte offset")
    (art / "encoding.txt").write_text("\n".join(keep) + "\n")
