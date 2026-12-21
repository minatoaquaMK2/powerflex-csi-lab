"""Offline checks. Revalidate every timed gRPC volume against golden receipts."""

import gzip, sys, statistics, re, json, collections
from pathlib import Path
import bench as b, judge, latency, loop

R = b.R
A = R / "results"


def check(ok, where):
    if not ok:
        raise ValueError(str(where))


def read(path):
    return json.loads(path.read_text())


def logs(folder):
    # Ignore timestamps and runtime counters only. Go map iteration order is unspecified.
    meta = read(folder / "meta.json")
    text = gzip.decompress((folder / "probe.log.gz").read_bytes()).decode()
    check(text.count("--- PASS: TestOpenOracle") == 2 and text.count("compared ") == 36, folder)
    if meta["mode"] == "stream":
        return
    parts = text.split("=== RUN   TestOpenPublish\n")[1:]
    ref = {}
    count = 0
    for (i, n, info, k, tag), chunk in zip(b.order(meta["mode"], True), parts, strict=True):
        rows = []
        for line in chunk.splitlines():
            if line.startswith("{"):
                x = json.loads(line)
                x.pop("time", None)
                if x.get("msg", "").startswith("resource statistics counter:"):
                    for key in ("HeapAlloc", "HeapReleased", "GoRoutines", "StackSys"):
                        x[key] = "*"
                rows.append(
                    re.sub("/tmp/TestOpenPublish[0-9]+/001", "$CASE", json.dumps(x, sort_keys=True))
                )
        if info:
            check(sum("Found VolumeContext entry" in l for l in rows) == (k + 2) * 7, folder)
        else:
            check(not rows, folder)
        count += len(rows)
        current = collections.Counter(rows)
        check(
            ref.setdefault((i, n, info), current) == current,
            "log content " + str((folder, i, n, info, tag)),
        )
    print(folder.parent.name, folder.name, count, "log records")


def independent(folder, r):
    # Equal-length batches: throughput ratio is inverse elapsed-time ratio.
    data = {}
    with gzip.open(folder / "stream.jsonl.gz") as f:
        for row, (_, n, _, _, tag) in zip(f, b.order("stream", True), strict=True):
            data.setdefault(n, {}).setdefault(tag, []).append(json.loads(row)["ns"])
    for n, times in data.items():
        gain = statistics.median(
            100 * (x - y) / y for x, y in zip(times["ref"], times["new"], strict=True)
        )
        key = "nvme1" if n < 0 else "sdc" + str(n)
        check(r[key]["vol_s"]["gain"] == round(gain, 2), key)


def audit():
    b.lock()
    for line in (R / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        check(b.sha(R / name) == digest, name)
    v1 = b.sha(R / "history/lock.v1")
    scan = b.sha(R / "history/lock.scan")
    v2 = b.sha(R / "lock.sha256")
    check(
        v1 == "413eb4a5a7180b3600cf833850312242a18473c8a0cdea9614bffe2d2923f199"
        and v2 == "eb175305956ef136284629f89f67e7861f3296800bc6d5d4e124a7227db04162",
        "locks",
    )
    check(
        (R / "history/bench.py.v1").read_text().replace("x / y - 1 if metric", "y / x - 1 if metric")
        == (R / "bench.py").read_text(),
        "scorer scope",
    )
    for name in ("scan", "profile"):
        d = A / name
        check(read(d / "meta.json")["lock"] == scan and b.analyze(d) == read(d / "summary.json"), d)
    f = A / "marginal"
    logs(f)
    m = read(f / "meta.json")
    check(
        m["ref"] == b.sha(R / "patches/r2.patch")
        and m["new"] == b.sha(R / "patches/r3.patch")
        and b.analyze(f) == read(f / "summary.json"),
        f,
    )
    for tag in ["r1", "r2", "r3", "full", "replication"]:
        d = A / tag
        full = tag in ("full", "replication")
        patch = R / "patches" / (("r3" if full else tag) + ".patch")
        v = read(d / "gate.json")
        check(
            v["accepted"]
            and v["failures"] == 0
            and v["tested"] == (11425 if full else 2425)
            and v["decision"] == "no-improvement",
            tag,
        )
        check(v["patch_sha256"] == b.sha(patch) == b.sha(d / "proposal.patch"), tag)
        check(
            v["mode"] == "exact_slots"
            and v["totals"] == v["conditional_floor"] == v["baseline"] == {"sdc": 11, "nvme": 16},
            tag,
        )
        check(
            v["grpc"]
            == dict(
                tested=37, rejected=[], waived=[], ordered=dict(tested=29, required=True, differences=[])
            ),
            tag,
        )
        check(
            v["lock"] == (v2 if tag == "replication" else v1)
            and v["tlc"]["detected"] == "pass"
            and "No error has been found" in (d / "proposal.txt").read_text(),
            tag,
        )
        if full:
            u = read(d / "summary.json")
            check(
                v["upstream"]
                and u["pass"]
                and u["patch_sha256"] == b.sha(patch)
                and u["unit_pass"] == 763
                and len(u["unit_skips"]) == 3
                and u["scenarios"]["passed"] == 842
                and u["steps"]["passed"] == 5994,
                tag,
            )
        for mode in ["confirm", "stream"] if full else ["trial"]:
            f = d / mode
            meta = read(f / "meta.json")
            check(
                meta["ref"] == "original" and meta["new"] == b.sha(patch) and meta["lock"] == v["lock"],
                f,
            )
            logs(f)
            r = b.analyze(f)
            old = tag == "full" and mode == "stream"
            check(r == read(f / ("rescored.json" if old else "summary.json")), f)
            if mode == "stream":
                independent(f, r)
                if old:
                    check(read(f / "summary.json")["sdc256"]["vol_s"]["gain"] < 0, "archived error")
                check(r["sdc256"]["vol_s"]["ci"][0] > 0, f)
                for p in ["sdc1", "nvme1"]:
                    rate = r[p]["vol_s"]
                    check(not (rate["gain"] < -5 and rate["ci"][1] < 0), p)
            else:
                check(judge.score(r) == ("control-regression" if tag == "r1" else "advance"), f)
        check(
            read(d / "performance.json")["decision"]
            == {"r1": "control-regression", "full": "no-throughput-win", "replication": "review"}.get(
                tag, "advance"
            ),
            d,
        )
    check(
        read(A / "race/summary.json")
        == dict(actors=96, wire=2, dst=62, patch_sha256=b.sha(patch), race_reports=0),
        "race",
    )
    check(
        latency.check(A / "delay") == read(A / "delay/summary.json")
        and (A / "delay/patch.sha256").read_text().strip() == b.sha(patch),
        "delay",
    )
    for name in ["fresh", "dropBroken", "memoize"]:
        check(
            ("No error has been found" if name == "fresh" else "Invariant Equivalent is violated")
            in (A / "model" / (name + ".txt")).read_text(),
            name,
        )
    print("PASS: two complete batches of 6144 volumes plus 1024 with delay, all receipts matched")


if __name__ == "__main__":
    audit()
