"""Compare an independent complete run with the primary record. Only time,
ordering of named tests and machine-specific build metadata are separate.
"""

import argparse
import gzip
import hashlib
import json
import shutil
from pathlib import Path

from runner.prepare import ROOT, digest

from .evaluate import pack, save
from .evidence import read

EXACT = (
    "search.json",
    "matrix.csv",
    "search-program.patch",
    "actors.json",
    "contention.json",
    "edge.json",
    "feedback-bound.json",
    "feedback.json",
    "lower.json",
    "model.json",
    "model-observed.json",
    "model-actors.json",
    "ordinal.json",
    "outside.json",
    "rpc.json",
    "warm.json",
    "tlc/observations.json",
    "tlc/projection.json",
)
VOLATILE = {
    "validation.json": ["seconds"],
    "upstream.json": ["elapsed_s"],
    "online.json": ["seconds"],
    "wire.json": ["ns"],
    "feedback-wire.json": ["ns"],
}


def strip(x, keys):
    if isinstance(x, dict):
        return {k: strip(v, keys) for k, v in x.items() if k not in keys}
    if isinstance(x, list):
        return [strip(v, keys) for v in x]
    return x


def normalize(file):
    if file.name == "upstream-tests.json.gz":
        return {k: sorted(v) for k, v in json.loads(gzip.decompress(file.read_bytes())).items()}
    if file.name in VOLATILE:
        return strip(read(file), VOLATILE[file.name])
    return read(file)


def compare(base, other):
    exact = list(EXACT)
    for name in ("search-rows", "traces", "rejections", "online/proposals"):
        exact.extend(str(p.relative_to(base)) for p in sorted((base / name).glob("*")) if p.is_file())
    exact.extend(["rpc.json.gz", "warm.json.gz"])
    if (other / "race.json").exists():
        exact.append("race.json")
    if (other / "descriptor.json").exists() and read(other / "descriptor.json") != read(
        base / "descriptor.json"
    ):
        raise ValueError("protobuf descriptor mismatch")
    evidence = {}
    for f in exact:
        a = base / f
        b = other / f
        same = digest(a) == digest(b)
        if not same:
            if not f.endswith(".gz") or gzip.decompress(a.read_bytes()) != gzip.decompress(
                b.read_bytes()
            ):
                raise ValueError("unexpected difference " + f)
        evidence[f] = dict(reference=digest(a), repeat=digest(b), byte_equal=same)
    for f in [*VOLATILE, "upstream-tests.json.gz"]:
        x = normalize(base / f)
        y = normalize(other / f)
        if x != y:
            raise ValueError("unexpected measurement difference " + f)
        evidence[f] = dict(
            reference=digest(base / f),
            repeat=digest(other / f),
            normalized=hashlib.sha256(pack(x)).hexdigest(),
        )
    patches = base / "patches" if (base / "patches").is_dir() else ROOT / "patches"
    static = {}
    for p in sorted(patches.glob("*.patch")):
        sha = digest(other / "patches" / p.name)
        if sha != digest(p):
            raise ValueError(p.name)
        static[p.name] = sha
    x = read(base / "offline.json")
    y = read(other / "offline.json")
    if any(x[tag]["packages"] != y[tag]["packages"] for tag in x):
        raise ValueError("offline tests")
    drivers = {tag: x[tag]["driver_sha256"] == y[tag]["driver_sha256"] for tag in x}
    out = {}
    for tag, z in read(base / "latency.json").items():
        for proto, items in z.items():
            othercell = read(other / "latency.json")[tag][proto]["5000"]
            out.setdefault(tag, {})[proto] = [
                {k: cell[k] for k in ("median_ms", "paired_reduction_pct", "interval")}
                for cell in (items["5000"], othercell)
            ]
    return dict(
        patches=static,
        driver_binaries_equal=drivers,
        records=evidence,
        excluded_metadata=VOLATILE,
        at_5ms=out,
        test_names="multiset of top-level Go test status and names",
        timings="independent measurements, never required to match",
        go=[read(d / "provenance.json")["go"] for d in (base, other)],
    )


def bundle(base, other, target):
    result = compare(base, other)
    if not all(result["driver_binaries_equal"].values()):
        raise ValueError("pinned build drift")
    save(target / "replication.json", result)
    dest = target / "repeat"
    dest.mkdir(exist_ok=True)
    for f in [
        "latency.csv",
        "latency.json",
        "agenda.json",
        "wire.json",
        "feedback-wire.json",
        "upstream.json",
        "upstream-tests.json.gz",
        "provenance.json",
        "offline.json",
        "validation.json",
        "online.json",
    ]:
        shutil.copyfile(other / f, dest / f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("directory", type=Path, help="the second run's final directory")
    args = ap.parse_args()
    result = compare(ROOT / "results", args.directory.resolve())
    print(
        json.dumps(
            {
                "drivers": result["driver_binaries_equal"],
                "matching_patches": len(result["patches"]),
                "checked_records": len(result["records"]),
                "at_5ms": result["at_5ms"],
            },
            indent=2,
        )
    )
