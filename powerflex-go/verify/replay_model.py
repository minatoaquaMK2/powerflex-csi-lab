"""Project all Go observations into TLC records. Deduplication preserves every
field visible to the TLA+ invariants. It discards unobserved data, not failures.
"""

import collections
import gzip
import json

from agent.rewrite import bit
from runner.build import batch
from runner.prepare import digest

from .cases import case
from .evaluate import pack, save
from .formal import check

REL = {
    "C": {"wrongsize", "wrongpool", "repool"},
    "A": {"other", "self", "gone", "noHost"},
    "S": {"empty", "deleted", "unregistered", "rotate", "connector"},
    "P": {"nodevice", "bindErr"},
}


def snapshots(sc, row, mode):
    flags = set(sc["flags"])
    p = sc["p"]
    nv = p == "nvme"
    host = "15d2cc7500010001" if "host2" in flags else "15d2cc7400010000" if nv else "d0f055a700000000"
    if "rehost" in flags:
        host = "d0f055a70000000f"
    stages = row["steps"]
    busy = sc["busy"]
    for i, s in enumerate(stages):
        rpc = s["rpc"]
        c = rpc == "C"
        prev = stages[i - 1] if i else {}
        ops = s["ops"]

        def unknown(k):
            return k in flags

        def ambiguous(entry):
            return entry.get("code") == "Internal" and (
                (entry["rpc"] == "C" and unknown("ambiguousC") and entry["creates"] == 1)
                or (entry["rpc"] == "A" and unknown("ambiguousA") and entry["maps"] == 1)
            )

        v = (s["reply"] or {}).get("volume", {})
        ctx = v.get("volume_context", {})
        tails = [o for o in ops if o.startswith("C.tail")]
        inst = (
            ""
            if "installErr" in flags
            else "1c078b073d75512d"
            if "install2" in flags
            else "1c078b073d75512c"
        )
        sn = "" if "reverseErr" in flags else "Archive" if "rename" in flags else "Gold"
        z = dict(
            rpc=rpc,
            code=s["code"],
            flags=sorted(flags & REL[rpc]),
            proto=p,
            gate=mode != "guarded" and c,
            last=i == len(stages) - 1,
            previous=prev.get("rpc", ""),
            acknowledged=prev.get("code") == "OK",
            retry=rpc in sc["lose"] or ambiguous(prev),
            ambiguous=ambiguous(prev),
            again=ambiguous(s),
            replied=s["reply"] is not None,
            creates=s["creates"],
            priorCreates=prev.get("creates", 0),
            maps=s["maps"],
            priorMaps=prev.get("maps", 0),
            tries=s["tries"],
            priorTries=prev.get("tries", 0),
            binds=len(s.get("mounts", [])),
            priorBinds=len(prev.get("mounts", [])),
            connections=sum(x.startswith("connect=") for x in s.get("local", [])),
            actualName=ctx.get("StoragePoolName", ""),
            poolName=sn if c else "",
            actualInstall=ctx.get("InstallationID", ""),
            install=inst if c else "",
            capacityKiB=int(v.get("capacity_bytes", 0)) // 1024,
            hasID=bool(v.get("volume_id")),
            tail=len(tails),
            tailLast=(not tails or ops[-len(tails) :] == tails),
            busy=busy if c else 0,
            readStatus="A.status" in ops,
            readExists="S.exists" in ops,
            readRegistry="S.registry" in ops,
            calls=len(ops) if rpc in ("P", "S") else 0,
            owner=s["owner"],
            target=host if not c else "",
        )
        yield z
        if c and s["code"] == "OK":
            busy = 0


def project(art):
    dest = art / "tlc"
    dest.mkdir(exist_ok=True)
    mult = collections.Counter()
    sources = {}
    count = 0
    for file in sorted((art / "traces").glob("*.jsonl.gz")):
        m = file.name.split("-")[0]
        sources[file.name] = 0
        with gzip.open(file) as f:
            for raw in f:
                c, u, v = json.loads(raw)
                for row in (u, v):
                    for z in snapshots(c, row, m):
                        mult[pack(z)] += 1
                        count += 1
                        sources[file.name] += 1
    if not mult:
        raise ValueError("empty traces")
    (dest / "observations.json").write_bytes(b"[" + b",\n".join(sorted(mult)) + b"]\n")
    result = dict(
        steps=count, distinct=len(mult), sources=sources, multiplicities=[mult[z] for z in sorted(mult)]
    )
    save(dest / "projection.json", result)
    print("projected", count, "transitions to", len(mult), "records", flush=True)
    return result


INV = "INVARIANT Effects Flow Receipt Mapping Staging Binding"


def check_records(jar, d, art, collect=True):
    root = art / "tlc"
    runs = {}
    stats = project(art) if collect else json.loads((root / "projection.json").read_text())
    _, runs["observations"] = check(
        jar,
        art,
        "GoSnapshots",
        "observations",
        INV,
        files={"observations.json": root / "observations.json"},
    )
    if stats["distinct"] != runs["observations"]["distinct"]:
        raise ValueError("record coverage")
    # No synthetic mutation of outcomes. Each record set below comes from executing the faulty Go change.
    failures = {
        "C.install": ("install2", "Receipt"),
        "C.check": ("repool", "Receipt"),
        "C.tail": ("", "Receipt"),
        "A.status": ("other", "Mapping"),
        "A.publisher": ("rehost", "Mapping"),
        "S.exists": ("deleted", "Staging"),
        "S.registry": ("unregistered", "Staging"),
        "S.connect": ("rotate", "Staging"),
    }
    for name, (flag, inv) in failures.items():
        c = case("nvme", flag or "normal", flag)
        out = d / "negative" / name
        if not (out / "dst.jsonl").exists():
            row = batch(d, d / "bin/search.test", out, [c], [bit(name)], True)[0]
        else:
            row = json.loads((out / "dst.jsonl").read_text())
        path = root / ("go-" + name + ".json")
        save(path, list(snapshots(c, row, "churn")))
        save(art / "rejections" / (name + ".json"), dict(case=c, row=row))
        _, runs["go-" + name] = check(
            jar, art, "GoSnapshots", "go-" + name, INV, inv, files={"observations.json": path}
        )
    stale = json.loads((art / "outside.json").read_text())["churn"]["sdc"]
    st = next(v for v in stale if "stale" in v["case"]["flags"])
    path = root / "go-stale.json"
    save(path, list(snapshots(st["case"], st["base"], "churn")))
    _, runs["go-stale"] = check(
        jar, art, "GoSnapshots", "go-stale", INV, "Binding", files={"observations.json": path}
    )
    save(art / "model-observed.json", dict(tlc_jar_sha256=digest(jar), runs=runs))
    return runs
