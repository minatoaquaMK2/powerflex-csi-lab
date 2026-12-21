"""Drive CSI over real local gRPC. Name faults by semantic slots, not
by sliding indices. The no-fault traces fix each program's event sequence.
A missing read cannot experience its own slot-specific fault.
"""

import gzip
import json

from runner.build import compile_test, execute

from .cases import MODES, PROTOS
from .evaluate import pack, save
from .formal import classify
from .shadow import firstdiff


def sites(record):
    keys, _ = classify(record)
    calls = [v for step in record["steps"] for v in step["http"]]
    return {
        key: dict(At=i, Method=x["method"], Path=x["path"])
        for i, (key, x) in enumerate(zip(keys, calls, strict=True), 1)
    }


def schedule(base, current):
    tasks = []
    for p in PROTOS:
        ref = sites(base[p])
        wire = sites(current[p])

        def add(name, action, point=""):
            where = wire.get(point, dict(At=0, Method="", Path=""))
            tasks.append(dict(P=p, Name=name, Action=action, **where))

        add("normal", "normal")
        for key in ref:
            add(key, "once", key)
        add("tail101", "exhaust", "C.tail")
        for key in ["C.commit", "A.map"]:
            add(key + "-ack", "committed", key)
        add("replay-all", "replay")
    return tasks


def observe(steps):
    return [
        dict(
            **{k: v for k, v in step.items() if k not in {"ns", "http"}},
            writes=[(q["path"], q["body"]) for q in step["http"] if q["method"] == "POST"],
        )
        for step in steps
    ]


def summarize(art, data, additional=None):
    ref = json.loads((art / "wire.json").read_text())
    ref["pool_fault"] = json.loads((art / "feedback-wire.json").read_text())
    if additional:
        ref.update(additional)
    summary = {}
    for tag, records in data.items():
        summary[tag] = {}
        tasks = schedule(ref["original"], ref[tag])
        for p in PROTOS:
            delta = {}
            errors = {}
            seen = total = attempts = 0
            for ev in tasks:
                if ev["P"] != p:
                    continue
                k = ev["Name"]
                row = records[p][k]
                base = data["original"][p][k]
                last = row["steps"][-1]
                actual = [q for s in row["steps"] for q in s["http"]]
                if row["sdk"] != len(actual) or row["at"] != ev["At"]:
                    raise ValueError(("count", row))
                if row["injected"] != (int(ev["At"] > 0) * (101 if k == "tail101" else 1)):
                    raise ValueError(("fault", tag, p, k))
                if ev["At"]:
                    if [q["status"] for q in actual].count(503) != row["injected"]:
                        raise ValueError("fault count")
                    expected = list(sites(ref[tag][p]).values())[: ev["At"]]
                    for a, v in zip(actual[: ev["At"]], expected, strict=True):
                        if (a["path"], a["method"]) != (v["Path"], v["Method"]):
                            raise ValueError("unaligned prefix")
                if k == "normal":
                    if (
                        observe(row["steps"]) != observe(ref[tag][p]["steps"])
                        or len(actual) != ref[tag][p]["calls"]
                    ):
                        raise ValueError(
                            (
                                "gRPC vs Go",
                                tag,
                                p,
                                firstdiff(observe(ref[tag][p]["steps"]), observe(row["steps"])),
                            )
                        )
                if k == "replay-all" and [s["stage"] for s in row["steps"]] != list("CCAASSPP"):
                    raise ValueError(("replay", tag, p, last["code"], row))
                a = observe(base["steps"])
                b = observe(row["steps"])
                diff = next((firstdiff(u, v) for u, v in zip(a, b) if u != v), None)
                if len(a) != len(b) and not diff:
                    diff = ["steps", len(a), len(b)]
                if base["durableVolume"] != row["durableVolume"]:
                    diff = ["durableVolume", base["durableVolume"], row["durableVolume"]]
                result = lambda v: [
                    v["steps"][-1]["stage"],
                    v["steps"][-1]["code"],
                    len(v["steps"][-1].get("mapped", [])),
                    len(v["steps"][-1].get("mounts", [])),
                ]
                if diff:
                    delta[k] = dict(first=list(diff), base=result(base), candidate=result(row))
                if last["code"] != "OK":
                    errors[k] = result(row)
                seen += 1
                total += row["sdk"]
                attempts += row["injected"]
            summary[tag][p] = dict(
                cases=seen, calls=total, errors=errors, differences=delta, injections=attempts
            )
    return summary


def run(d, art):
    ref = json.loads((art / "wire.json").read_text())
    ref["pool_fault"] = json.loads((art / "feedback-wire.json").read_text())
    data = {}
    for tag in ["original", *MODES, "pool_fault"]:
        patch = None if tag == "original" else art / "patches" / (tag + ".patch")
        b = compile_test(d, "shadow-" + tag, patch, shadow=True)
        tasks = schedule(ref["original"], ref[tag])
        command = '"$PF_IN/service.test" -test.run "^TestPFShadow$" -test.v >"$PF_OUT/trace.log" 2>&1'
        dest = execute(d, b, d / "rpc" / tag, command, {"scenarios.json": json.dumps(tasks)})
        rows = {p: {} for p in PROTOS}
        for ev, r in zip(
            tasks, map(json.loads, (dest / "rpc.jsonl").read_text().splitlines()), strict=True
        ):
            if [ev["Name"], ev["P"]] != [r["case"], r["protocol"]]:
                raise ValueError("case order")
            rows[r["protocol"]][r["case"]] = r
        data[tag] = rows
        print(tag, len(tasks), flush=True)
    (art / "rpc.json.gz").write_bytes(gzip.compress(pack(data), mtime=0))
    summary = summarize(art, data)
    save(art / "rpc.json", summary)
    return summary
