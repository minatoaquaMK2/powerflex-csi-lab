"""Assemble the self-contained report from the measured JSON/CSV evidence."""

import argparse
import csv
import gzip
import json
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
A = ROOT / "results"


def load(key):
    return json.loads((A / (key + ".json")).read_text())


def dataset():
    data = {
        k: load(k)
        for k in (
            "online",
            "lower",
            "wire",
            "feedback",
            "feedback-bound",
            "warm",
            "validation",
            "ordinal",
            "latency",
            "scale",
            "direct/scale",
            "contention",
            "rpc",
        )
    }
    data["wire"]["pool_fault"] = load("feedback-wire")
    data["keys"] = load("search")["keys"]
    data["plans"] = load("search")["plans"]
    data["patch"] = {p.stem: p.read_text() for p in (ROOT / "patches").glob("*.patch")}
    data["patch"]["direct"] = (A / "direct/patches/direct.patch").read_text()
    data["source"] = json.loads((ROOT / "runner/source.json").read_text())
    data["deep"] = {}
    for m in ("guarded", "late_gate", "churn", "pool_fault", "exact_slots"):
        root = "climb/" + m
        runs = load(root + "/trials")
        for i, r in enumerate(runs, 1):
            label = f"{i:02d}-{r['edit']}"
            patch = A / root / "proposals" / (label + ".patch")
            if sha256(patch.read_bytes()).hexdigest() != r["verdict"]["patch_sha256"]:
                raise ValueError(label)
            r["patch"] = patch.read_text()
            if not r["kept"]:
                filename = "evidence" if r["verdict"]["failures"] else "grpc-counterexample"
                r["replay"] = load(root + "/checks/" + label + "/" + filename)
        data["deep"][m] = dict(result=load(root + "/result"), trials=runs)
    data["stream"] = load("stream") if (A / "stream.json").exists() else None
    data["matrix"] = {"nvme": [], "sdc": []}
    with (A / "matrix.csv").open() as src:
        for r in csv.DictReader(src):
            p = r["protocol"]
            if int(r["mask"]) != len(data["matrix"][p]):
                raise ValueError("ordering")
            data["matrix"][p].append(
                [int(r["normal_requests"]), r["hits_casp"]]
                + [r["first_failure_" + k].split("/")[-1] for k in ("guarded", "late_gate", "churn")]
            )
    for i, entry in enumerate(data["online"], 1):
        f = A / "online/proposals" / f"{i:02d}-{entry['edit']}.patch"
        if sha256(f.read_bytes()).hexdigest() != entry["patch_sha256"]:
            raise ValueError(f.name)
        entry["patch"] = f.read_text()
        if not entry["kept"]:
            entry["replay"] = load("online/" + entry["edit"])
    data["upstream"] = {
        k: dict(
            passed=v["pass"],
            unit=v["unit_pass"],
            features=v["scenarios"]["passed"],
            first=v.get("first_churn_failure", ""),
        )
        for k, v in load("upstream").items()
    }
    raw = json.loads(gzip.decompress((A / "rpc.json.gz").read_bytes()))
    data["calls"] = compact(raw)
    second = json.loads(gzip.decompress((A / "ordered.json.gz").read_bytes()))
    data["orderedCalls"] = compact(second["executions"])
    data["rules"] = second["rules"]
    data["ordinalDiff"] = {
        tag: {
            p: {k: rec for k, rec in cases.items() if rec["first"]} for p, cases in z["details"].items()
        }
        for tag, z in load("ordered")["versions"].items()
    }
    data["summary"] = {
        "snapshots": load("tlc/projection")["distinct"],
        "steps": load("tlc/projection")["steps"],
        "search": load("search")["runs"],
        "negative": load("model-observed")["runs"],
        "repeat": load("repeat/latency"),
    }
    return data


def compact(raw):
    calls = {}
    for tag, group in raw.items():
        calls[tag] = {}
        for p, items in group.items():
            records = calls[tag][p] = {}
            for k, x in items.items():
                last = x["steps"][-1]
                creation = next(
                    (v["response"] for v in x["steps"] if v["stage"] == "C" and v.get("response")), None
                )
                fields = creation["volume"]["volume_context"] if creation else {}
                records[k] = dict(
                    injected=x["injected"],
                    sdk=x["sdk"],
                    maps=len(last.get("mapped", [])),
                    binds=len(last.get("mounts", [])),
                    pool=fields.get("StoragePoolName"),
                    install=fields.get("InstallationID"),
                    sequence=[[v["stage"], v["code"], len(v["http"])] for v in x["steps"]],
                )
    return calls


def build(dest):
    content = (HERE / "template.html").read_text()
    content = content.replace("@CSS@", (HERE / "styles.css").read_text()).replace(
        "@JS@", (HERE / "main.js").read_text()
    )
    raw = json.dumps(dataset(), ensure_ascii=False, separators=(",", ":"), sort_keys=True).replace(
        "<", r"\u003c"
    )
    content = content.replace("@MEASUREMENTS@", raw)
    dest.write_text(content)
    print(dest, len(content.encode()), "bytes")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--output", type=Path, default=ROOT / "PowerFlex-Go.html")
    build(cli.parse_args().output)
