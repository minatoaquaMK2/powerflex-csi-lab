"""Read-only audit of the distributed evidence. No Git, Go, Java, or network
is needed for audit(). Running model checkers again is a separate operation.
"""

import collections
import csv
import gzip
import hashlib
import itertools
import json
import shutil
import tempfile
from pathlib import Path

from agent import feedback, loop, search
from agent.rewrite import KEYS, bit, masks, names
from runner.prepare import PIN, ROOT, digest
from telemetry import bench

from . import actors, formal, ordinal, replay_model, rpc, warm
from .cases import MODES, PROTOS, challenges, promotion, train, validation
from .evidence import read
from .shadow import counts, judge, semantic


def need(ok, explanation):
    if not ok:
        raise ValueError("audit failed: " + str(explanation))


def packed(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def manifest():
    p = ROOT / "SHA256SUMS"
    if not p.exists():
        return 0
    n = 0
    for entry in p.read_text().splitlines():
        value, name = entry.split("  ", 1)
        need(digest(ROOT / name) == value, ("bundle hash", name))
        n += 1
    return n


def search_table(art, deep):
    measured = read(art / "search.json")
    need(measured["search_patch"] == digest(art / "search-program.patch"), "matrix patch")
    with (art / "matrix.csv").open() as f:
        table = list(csv.DictReader(f))
    need(len(table) == sum(len(masks(p)) for p in PROTOS), "mask coverage")
    n = 0
    for p in PROTOS:
        cases = promotion(p)
        records = [r for r in table if r["protocol"] == p]
        need([int(r["mask"]) for r in records] == list(masks(p)), ("masks", p))
        n += len(records) * len(cases)
        index = {}
        for r in records:
            m = int(r["mask"])
            need(names(m) == r["edits"].split(), ("labels", p, m))
            need(int(r["normal_requests"]) == sum(map(int, r["hits_casp"].split("/"))), "stage sums")
        if deep:
            for start in range(0, len(records), 256):
                with gzip.open(art / "search-rows" / (p + str(start) + ".jsonl.gz")) as source:
                    for r in records[start : start + 256]:
                        m = int(r["mask"])
                        cases_by_id = {}
                        for sc in cases:
                            row = json.loads(next(source))
                            need((row["mask"], row["id"]) == (m, sc["id"]), ("order", p, m, sc))
                            cases_by_id[sc["id"]] = row
                        normal = cases_by_id[p + "/normal"]
                        need(
                            int(r["normal_requests"]) == normal["calls"]
                            and counts(normal) == list(map(int, r["hits_casp"].split("/"))),
                            "matrix costs",
                        )
                        item = index[m] = dict(cost=normal["calls"])
                        for profile in MODES:
                            errs = {}
                            for c in train(p, profile):
                                v = judge(c, cases_by_id[c["id"]], profile)
                                if v:
                                    errs[c["id"]] = v
                            need(
                                next(iter(errs), "") == r["first_failure_" + profile],
                                ("rejection", p, m, profile),
                            )
                            item[profile] = errs
                        outside = [
                            s["id"]
                            for s in challenges(p)
                            if judge(s, cases_by_id[s["id"]], "churn", True)
                        ]
                        need(outside == r["extra_failures"].split(), ("challenge", p, m))
                    need(next(source, None) is None, "extra observations")
        for mode in MODES:
            plan = measured["plans"][mode][p]
            ok = [r for r in records if not r["first_failure_" + mode]]
            best = min(int(r["normal_requests"]) for r in ok)
            need(best == plan["cost"] and len(ok) == plan["passing"], ("best plan", mode, p))
            need(
                plan["minimal"] == [int(r["mask"]) for r in ok if int(r["normal_requests"]) == best],
                "minimizers",
            )
            if deep:
                need(search.synthesize(p, mode, index) == plan, ("re-run synthesis", p, mode))
    need(n == measured["runs"], "search run count")
    return n


def traces(art, deep):
    reports = read(art / "validation.json")
    reports["pool_fault"] = read(art / "feedback.json")
    total = seeds = steps = 0
    for name, record in reports.items():
        m = name if name in MODES else "churn"
        for p in PROTOS:
            r = record[p]
            total += r["pairs"]
            seeds += r["seeds"]
            hist = {int(k): v for k, v in r["saved_calls"].items()}
            need(min(hist) >= 0 and sum(hist.values()) == r["pairs"], (name, p, "per-case cost"))
            need(r["divergences"] == 0 and r.get("dynamic_differences", 0) == 0, "recorded mismatch")
            need(
                r["base_calls"] - r["candidate_calls"] == sum(k * v for k, v in hist.items()),
                "cost checksum",
            )
            if not deep:
                continue
            cases = (
                feedback.extra_cases(p, r["seeds"])
                if name == "pool_fault"
                else validation(p, m, r["seeds"], r["first"])
            )
            h = hashlib.sha256()
            seen = collections.Counter()
            last = collections.Counter()
            sum1 = sum2 = reached = 0
            file = art / "traces" / (name + "-" + p + ".jsonl.gz")
            with gzip.open(file) as f:
                for expected, data in zip(cases, f, strict=True):
                    h.update(data)
                    sc, a, b = json.loads(data)
                    need(sc == expected, ("schedule", file.name, sc["id"]))
                    for x in (a, b):
                        steps += len(x["steps"])
                        err = judge(sc, x, m, True)
                        if err:
                            raise ValueError((file.name, sc["id"], err))
                    need(semantic(a) == semantic(b), ("effects", file.name, sc["id"]))
                    seen[a["calls"] - b["calls"]] += 1
                    sum1 += a["calls"]
                    sum2 += b["calls"]
                    z = b["steps"][-1]
                    last[z["rpc"] + "." + z["code"]] += 1
                    if set(sc["flags"]) & {"reverseErr", "rename"} and any(
                        o.startswith("C.poolName") for o in a["steps"][0]["ops"]
                    ):
                        reached += 1
            need(seen == hist and (sum1, sum2) == (r["base_calls"], r["candidate_calls"]), file.name)
            if name in MODES:
                need(
                    h.hexdigest() == r["sha256_uncompressed"] and last == r["outcomes"],
                    ("trace digest", file.name),
                )
            else:
                need(reached == r["reached"], "promoted fault count")
    project = read(art / "tlc/projection.json")
    need(
        sum(project["multiplicities"]) == project["steps"] and (not deep or project["steps"] == steps),
        "projection counts",
    )
    return dict(
        pairs=total, seeded_pairs=seeds, steps=project["steps"], distinct_snapshots=project["distinct"]
    )


def link(art, patches):
    data = read(art / "wire.json")
    data["pool_fault"] = read(art / "feedback-wire.json")
    plans = read(art / "search.json")["plans"]
    lower = read(art / "lower.json")
    expanded = read(art / "feedback-bound.json")
    checked = read(art / "feedback.json")
    scores = {}
    for tag, records in data.items():
        scores[tag] = {}
        if tag != "original":
            meta = plans[tag] if tag in plans else checked
            need(digest(patches / (tag + ".patch")) == meta["sha256"], tag + " patch")
        for p, r in records.items():
            sites, writes = formal.classify(r)
            need(r["sdk"] == r["calls"] == len(sites) and len(writes) == 2, "HTTP observations")
            need(r["responses_bytes"] == sum(q["bytes"] for s in r["steps"] for q in s["http"]), "bytes")
            need(
                rpc.observe(r["steps"]) == rpc.observe(data["original"][p]["steps"]),
                "wire receipts, writes, mounts",
            )
            if tag in plans:
                z = lower[tag][p]
                cuts = [set(c["reads"]) for c in z["witnesses"]]
                need(
                    sites == z["wire"] and len(sites) == z["lower"] == plans[tag][p]["cost"],
                    "wire vs bound",
                )
                need(all(set(sites) & c for c in cuts), "coverage")
                keys = set(z["baseline"]) - writes
                for n in range(len(sites) - len(writes)):
                    need(
                        not any(all(set(s) & c for c in cuts) for s in itertools.combinations(keys, n)),
                        "cheaper cover",
                    )
            else:
                m = "pool_fault" if tag == "pool_fault" else "exact_slots"
                need(sites == expanded[m][p]["sites"] and len(sites) == expanded[m][p]["requests"], m)
            scores[tag][p] = len(sites)
    proposals = read(art / "online.json")
    need({r["edit"] for r in proposals} == set(KEYS) and len(proposals) == len(KEYS), "online coverage")
    cur = 0
    best = scores["original"]
    for i, r in enumerate(proposals, 1):
        patch = art / "online/proposals" / f"{i:02d}-{r['edit']}.patch"
        need(
            digest(patch) == r["patch_sha256"] and r["proposal"] == cur | bit(r["edit"]),
            "proposal order",
        )
        if r["kept"]:
            need(
                r["accepted"] and not r["failures"] and sum(r["totals"].values()) < sum(best.values()),
                "hill climb",
            )
            cur = r["proposal"]
            best = r["totals"]
        else:
            fail = read(art / "online" / (r["edit"] + ".json"))
            need(
                r["totals"] is None
                and judge(fail["schedule"], fail["execution"], "churn", True) == r["violation"],
                "counterexample",
            )
        need(cur == r["retained"] and best == r["cost"], "rollback")
    need(
        digest(art / "online/winner.patch") == plans["churn"]["sha256"] and best == scores["churn"],
        "independent optimum",
    )
    return scores


def time_records(art, quick):
    measurements = read(art / "latency.json")
    if not quick:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            for name in ("wire.json", "feedback-wire.json", "agenda.json", "latency.csv"):
                shutil.copyfile(art / name, t / name)
            bench.analyze(t)
            need(read(t / "latency.json") == measurements, ("bootstrap recalculation", art))
    return sum(z["samples"] for q in measurements.values() for t in q.values() for z in t.values())


def check_repeat(art, patches, quick):
    from . import replication
    from .evaluate import pack

    record = read(art / "replication.json")
    repeat = art / "repeat"
    need(record["patches"] == {p.name: digest(p) for p in patches.glob("*.patch")}, "replicated diffs")
    a, b = read(art / "offline.json"), read(repeat / "offline.json")
    need(a == b and record["driver_binaries_equal"] == {k: True for k in a}, "driver binaries")
    need(read(art / "provenance.json") == read(repeat / "provenance.json"), "source and toolchain")
    need(read(art / "agenda.json") == read(repeat / "agenda.json"), "cross-over design")
    need(record["excluded_metadata"] == replication.VOLATILE, "replication exclusions")
    expected = {
        *replication.EXACT,
        *replication.VOLATILE,
        "upstream-tests.json.gz",
        "rpc.json.gz",
        "warm.json.gz",
        "race.json",
    }
    for folder in ("search-rows", "traces", "rejections", "online/proposals"):
        expected.update(
            str(p.relative_to(art))
            for p in (art / folder).iterdir()
            if p.is_file() and not p.name.startswith(".")
        )
    need(set(record["records"]) == expected, "replication coverage")
    for name, pair in record["records"].items():
        need(digest(art / name) == pair["reference"], ("primary digest", name))
        if "normalized" in pair:
            need(digest(repeat / name) == pair["repeat"], ("replica digest", name))
            for root in (art, repeat):
                h = hashlib.sha256(pack(replication.normalize(root / name))).hexdigest()
                need(h == pair["normalized"], ("normalized trial", name))
        else:
            # Identical large logs are included once. A fresh 'experiment' can regenerate the other copy.
            need(pair["byte_equal"] and pair["reference"] == pair["repeat"], ("exact replica", name))
    for i, root in enumerate((art, repeat)):
        times = read(root / "latency.json")
        for tag, ps in times.items():
            for p, cells in ps.items():
                need(
                    {k: cells["5000"][k] for k in ("median_ms", "interval", "paired_reduction_pct")}
                    == record["at_5ms"][tag][p][i],
                    ("repeat statistics", i, tag, p),
                )
    return dict(records=len(expected), drivers=len(a), samples=time_records(repeat, quick))


def audit(art, quick=False):
    from runner.snapshot import check as check_sources

    loop.check_frozen()
    n = manifest()
    need(check_sources() == 18, "local driver and SDK blobs")
    shipped = art == ROOT / "results"
    patches = ROOT / "patches" if shipped else art / "patches"
    need(read(art / "provenance.json")["pin"] == PIN, "source revision")
    if (art / "descriptor.json").exists():
        need(read(art / "descriptor.json")["identical"], "proto")
    scores = link(art, patches)
    runs = search_table(art, not quick)
    checked = traces(art, not quick)
    raw = packed(art / "rpc.json.gz")
    r = rpc.summarize(art, raw)
    need(r == read(art / "rpc.json"), "gRPC replay")
    ordinal_executions = None
    if shipped:
        from . import ordered

        verified = ordered.summarize(packed(art / "ordered.json.gz"), raw["original"])
        need(verified == read(art / "ordered.json"), "same gateway rules")
        ordinal_executions = verified["executions"]
    need(
        ordinal.derive(raw) == {k: v for k, v in read(art / "ordinal.json").items() if k != "check"},
        "ordinal inference",
    )
    need(warm.score(packed(art / "warm.json.gz"), art) == read(art / "warm.json"), "warm stream")
    for p, x in read(art / "ordinal.json")["including_exhaustion"].items():
        need(x["lower"] == scores["original"][p], "strict lower bound")
    for tag, ls in read(art / "actors.json").items():
        need(len(ls) == 96, (tag, "actor coverage"))
        for row in ls:
            expect = actors.expects(row["order"], row["same"], row["ambiguous"], row["weak"])
            need(all(row[k] == v for k, v in expect.items()), ("contenders", tag, row["order"]))
    for name in ["model", "model-observed", "model-actors"]:
        tests = read(art / (name + ".json"))
        for k, x in tests.get("runs", tests).items():
            need(x["expected"] == x["detected"], ("TLC", k))
            file = ("actors-" if name == "model-actors" else "") + k
            text = (art / "tlc" / (file + ".txt")).read_text()
            msg = (
                "No error has been found"
                if x["expected"] == "pass"
                else "Invariant " + x["expected"] + " is violated"
            )
            need(msg in text, ("TLC log", k))
    if (art / "tlc-old").is_dir():
        need(read(art / "tlc-old/lower.json") == read(art / "lower.json"), "legacy TLA+")
    up = (art / "upstream.json").exists()
    if up:
        u = read(art / "upstream.json")
        logs = packed(art / "upstream-tests.json.gz")
        for tag in scores:
            src = u[tag].get("shared_run", tag)
            need(u[tag]["pass"] and u[tag]["scenarios"]["passed"] == 842, "upstream tests")
            need(
                sum(z.startswith("--- PASS:") for z in logs[src]) == u[tag]["unit_pass"] == 763,
                "upstream list",
            )
            if tag != "original":
                need(
                    u[tag]["patch_sha256"] == digest(patches / (tag + ".patch")), ("upstream hash", tag)
                )
        for k, v in read(art / "offline.json").items():
            need(all(x["ok"] for x in v["packages"].values()), ("driver", k))
    race = (art / "race.json").is_file()
    if race:
        need(
            all(r["race_reports"] == 0 and r["actors"] == 96 for r in read(art / "race.json").values()),
            "-race",
        )
    if shipped:
        need(up and race, "complete package")
    latency_samples = time_records(art, quick)
    repeat = check_repeat(art, patches, quick) if shipped else None
    climb = stream_volumes = None
    if shipped:
        from . import climbs

        climb = climbs.check(art, patches, scores)
        from telemetry import stream

        sample = read(art / "stream.json")
        if not quick:
            need(stream.analyze(art) == sample, "gRPC throughput replay")
        stream_volumes = sample["volumes"]
    if (art / "scale.json").exists():
        from telemetry import scale

        need(scale.analyze(art) == read(art / "scale.json"), "host scale")
    if (art / "direct").exists():
        from agent import direct
        from telemetry import scale

        root = art / "direct"
        data = scale.analyze(root)
        decision = read(root / "decision.json")
        need(data == read(root / "scale.json"), "local computation measurements")
        need(digest(root / "patches/direct.patch") == decision["patch_sha256"], "local CPU patch")
        need(decision["rule"] == direct.RULE and direct.decide(data) == decision["keep"], "CPU rule")
        gate = read(root / "gate.json")
        need(
            gate["accepted"]
            and gate["totals"] == gate["baseline"]
            and gate["upstream"]
            and not gate["grpc"]["waived"],
            "local CPU contract",
        )
    return dict(
        result="PASS",
        bundle_files=n,
        full_trace_replay=not quick,
        requests=scores,
        upstream=up,
        race=race,
        search_runs=runs,
        **checked,
        grpc=sum(x["cases"] for t in r.values() for x in t.values()),
        additional_ordered_grpc=ordinal_executions,
        deep_climbs=climb,
        stream_volumes=stream_volumes,
        latency_samples=latency_samples,
        repeat=repeat,
    )


def replay(jar, d, legacy_jar=None):
    """Reconstruct the TLC inputs from the immutable raw evidence and re-run both positive and negative cases."""
    from lab import legacy

    if d.exists() and any(d.iterdir()):
        raise ValueError("models --work requires an empty path")
    d.mkdir(exist_ok=True, parents=True)
    art = d / "evidence"
    src = ROOT / "results"
    art.mkdir()
    for f in ("wire", "feedback-wire", "feedback", "edge", "outside", "actors"):
        shutil.copyfile(src / (f + ".json"), art / (f + ".json"))
    shutil.copyfile(src / "rpc.json.gz", art / "rpc.json.gz")
    shutil.copytree(src / "traces", art / "traces")
    for f in (src / "rejections").glob("*.json"):
        dest = d / "negative" / f.stem
        dest.mkdir(parents=True)
        (dest / "dst.jsonl").write_bytes(json.dumps(read(f)["row"]).encode() + b"\n")
    formal.policies(jar, art, {})
    formal.expanded(jar, art)
    replay_model.check_records(jar, d, art, True)
    actors.model(jar, art)
    ordinal.model(jar, art)
    if legacy_jar:
        legacy(legacy_jar, art)
    for name in (
        "lower",
        "model",
        "model-observed",
        "model-actors",
        "feedback-bound",
        "ordinal",
        "tlc/projection",
    ):
        need(read(src / (name + ".json")) == read(art / (name + ".json")), "reproduced " + name)
    need(
        digest(src / "tlc/observations.json") == digest(art / "tlc/observations.json"),
        "TLC observations",
    )
    print("TLC reproduction PASS", art)
