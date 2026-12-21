"""A gateway that only knows (current CSI call, HTTP path, read ordinal).
Every binary receives exactly the same JSON, derived entirely from baseline
observations. Omitted requests cannot shift the injection to a named site.
"""

import gzip
import hashlib
import json
from collections import Counter

from runner.build import compile_test, execute
from runner.prepare import ROOT

from .cases import MODES, PROTOS
from .evaluate import pack, save
from .rpc import observe
from .shadow import firstdiff

TAGS = ["original", *MODES, "pool_fault", "direct"]
EMPTY = ["empty2", "withdraw2"]


def read_rpc():
    return json.loads(gzip.decompress((ROOT / "results/rpc.json.gz").read_bytes()))


def plans(orig):
    tasks = []
    for p in PROTOS:
        base = orig[p]
        tasks.append(dict(P=p, Name="normal", Action="normal"))
        numbers = Counter()
        names = {x["at"]: k for k, x in base.items() if x["injected"] == 1 and not k.endswith("-ack")}
        i = 0
        for s in base["normal"]["steps"]:
            for q in s["http"]:
                i += 1
                if q["method"] != "GET":
                    continue
                key = (s["stage"], q["path"])
                numbers[key] += 1
                task = dict(
                    P=p,
                    Name=names[i],
                    Action="once",
                    Stage=key[0],
                    Method="GET",
                    Path=key[1],
                    Ordinal=numbers[key],
                )
                tasks.append(task)
                if i == base["tail101"]["at"]:
                    tasks.append({**task, "Name": "tail101", "Action": "exhaust"})
                if (
                    p == "nvme"
                    and key[0] == "A"
                    and key[1].endswith("/relationships/Sdc")
                    and numbers[key] == 2
                ):
                    tasks.extend(
                        {**task, "Name": label, "Action": act}
                        for label, act in zip(EMPTY, ("empty", "withdraw"))
                    )
    return tasks


def run_binary(d, folder, binary, tasks):
    dst = execute(
        d,
        binary,
        folder,
        '"$PF_IN/service.test" -test.run "^TestPFShadow$" -test.v >"$PF_OUT/trace.log" 2>&1',
        {"scenarios.json": pack(tasks).decode()},
    )
    out = {p: {} for p in PROTOS}
    for plan, row in zip(
        tasks, map(json.loads, (dst / "rpc.jsonl").read_text().splitlines()), strict=True
    ):
        p, k = plan["P"], plan["Name"]
        if (row["protocol"], row["case"]) != (p, k) or k in out[p]:
            raise ValueError("scenario order")
        out[p][k] = row
    return out


def check_case(task, record, healthy):
    p, k = task["P"], task["Name"]
    flat = lambda r: [(s["stage"], v) for s in r["steps"] for v in s["http"]]
    actual = flat(record)
    if record["sdk"] != len(actual) or record["at"] or (p, k) != (record["protocol"], record["case"]):
        raise ValueError(("gateway count", p, k))
    if k == "normal":
        if record["injected"] or [s["code"] for s in record["steps"]] != ["OK"] * 4:
            raise ValueError("unhealthy")
        return

    def matches(r):
        return [
            i
            for i, (stage, q) in enumerate(flat(r))
            if (stage, q["method"], q["path"]) == (task["Stage"], task["Method"], task["Path"])
        ]

    base = matches(healthy)
    j = task["Ordinal"] - 1
    if j >= len(base):
        if (
            record["injected"]
            or record["steps"] != healthy["steps"]
            or record["durableVolume"] != healthy["durableVolume"]
        ):
            raise ValueError(("absent ordinal", p, k))
        return
    start = base[j]
    if actual[:start] != flat(healthy)[:start] or matches(record)[j] != start:
        raise ValueError(("prefix", p, k))
    hits = matches(record)[j:]
    if task["Action"] not in ("exhaust", "withdraw"):
        hits = hits[:1]
    if len(hits) != record["injected"] or not hits:
        raise ValueError(("missed injection", p, k))
    if k == "tail101" and len(hits) != 101:
        raise ValueError("exhaustion")
    for i, (_, q) in enumerate(actual):
        if i in hits and k in EMPTY:
            if q["bytes"] != 2 or q["status"] != 200:
                raise ValueError("not an empty list")
        elif q["status"] != (503 if i in hits else 200):
            raise ValueError(("HTTP status", p, k, i))


def show(row):
    s = row["steps"][-1]
    return [s["stage"], s["code"], len(s.get("mapped", [])), len(s.get("mounts", []))]


def effects(row):
    observed = {s["stage"]: s for s in observe(row["steps"])}
    if len(observed) != len(row["steps"]):
        raise ValueError("unexpected repeated gRPC call")
    return {"steps": observed, "created": row["durableVolume"]}


def analyze(tasks, baseline, rows):
    results = {p: {} for p in PROTOS}
    for plan in tasks:
        p, k = plan["P"], plan["Name"]
        ref = baseline[p][k]
        rec = rows[p][k]
        check_case(plan, rec, rows[p]["normal"])
        diff = firstdiff(effects(ref), effects(rec))
        results[p][k] = dict(
            base=show(ref),
            candidate=show(rec),
            injected=rec["injected"],
            first=json.loads(pack(diff)) if diff else None,
        )
    return results


def summarize(data, original):
    tasks = plans(original)
    if tasks != data["rules"]:
        raise ValueError("rule drift")
    base = data["executions"]["original"]
    for plan in tasks:
        p, k = plan["P"], plan["Name"]
        if k not in EMPTY and {**original[p][k], "at": 0} != base[p][k]:
            raise ValueError(("original ordinal drift", p, k))
    if set(data["executions"]) != set(TAGS):
        raise ValueError("missing static build")
    report = {}
    for tag, rows in data["executions"].items():
        info = analyze(tasks, base, rows)
        differences = {p: [k for k, y in v.items() if y["first"]] for p, v in info.items()}
        count = sum(map(len, differences.values()))
        report[tag] = dict(
            cases=len(tasks), differences=differences, num_differences=count, details=info
        )
    if report["original"]["num_differences"] or report["direct"]["num_differences"]:
        raise ValueError("control drift")
    return dict(
        rules_sha256=hashlib.sha256(pack(tasks)).hexdigest(),
        versions=report,
        executions=sum(x["cases"] for x in report.values()),
    )


def run(d):
    folder = d / "ordered"
    folder.mkdir()
    art = folder / "evidence"
    art.mkdir()
    original = read_rpc()["original"]
    tasks = plans(original)
    data = dict(rules=tasks, executions={})
    for tag in TAGS:
        patch = (
            ROOT / "results/direct/patches/direct.patch"
            if tag == "direct"
            else None
            if tag == "original"
            else ROOT / "patches" / (tag + ".patch")
        )
        b = compile_test(d, "nth-" + tag, patch, shadow=True)
        r = run_binary(d, folder / tag, b, tasks)
        data["executions"][tag] = r
        result = analyze(tasks, data["executions"]["original"], r)
        print(
            tag,
            len(tasks),
            [
                (p, k, x["base"], x["candidate"])
                for p, v in result.items()
                for k, x in v.items()
                if x["first"]
            ],
            flush=True,
        )
    (art / "ordered.json.gz").write_bytes(gzip.compress(pack(data), mtime=0))
    report = summarize(data, original)
    save(art / "ordered.json", report)
    print("Ordered replay PASS", report["executions"], art, flush=True)
