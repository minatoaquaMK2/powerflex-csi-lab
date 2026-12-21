"""Release measurements and blind Go differential execution."""

import collections
import gzip
import hashlib
import json
import time

from runner.build import WIRE, batch, compile_test, execute

from .cases import MODES, PROTOS, challenges, grid, seed, train
from .shadow import counts, firstdiff, judge, semantic

FIRST = 711000
N = 10_000


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")


def pack(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def build_fixed(d, art):
    for m in ["original", *MODES]:
        q = None if m == "original" else art / "patches" / (m + ".patch")
        b = compile_test(d, "release-wire-" + m, q)
        execute(d, b, d / "wire" / m, WIRE)
        compile_test(d, "release-dst-" + m, q, dst=True)


def wire(d, art):
    data = {}
    replies = {}
    for m in ["original", *MODES]:
        data[m] = {}
        for row in map(json.loads, (d / "wire" / m / "wire.jsonl").read_text().splitlines()):
            p = row["protocol"]
            assert p not in data[m]
            steps = row["steps"]
            if [s["stage"] for s in steps] != list("CASP") or any(s["code"] != "OK" for s in steps):
                raise ValueError("incomplete RPCs")
            requests = [x for s in steps for x in s["http"]]
            posts = [(x["path"], x["body"]) for x in requests if x["method"] == "POST"]
            if (
                len(posts) != 2
                or len(requests) != row["sdk"]
                or any(x["status"] != 200 for x in requests)
            ):
                raise ValueError("bad wire")
            events = [{k: v for k, v in s.items() if k not in {"ns", "http"}} for s in steps]
            if m == "original":
                replies[p] = (events, posts)
            if (events, posts) != replies[p]:
                raise ValueError((m, p, "wire outcome differs", firstdiff(replies[p], (events, posts))))
            if events[-1].get("mounts", []) != [
                dict(Device="$CASE/block", Source="", Path="$CASE/target", Opts=["bind"], Type="")
            ]:
                raise ValueError("bad mount")
            data[m][p] = dict(
                steps=steps,
                vector=[len(s["http"]) for s in steps],
                calls=len(requests),
                sdk=row["sdk"],
                responses_bytes=sum(x["bytes"] for x in requests),
                posts=len(posts),
            )
        if set(data[m]) != set(PROTOS):
            raise ValueError("missing protocol")
    save(art / "wire.json", data)
    return data


def validate(d, art, n=N, first=FIRST, chunk=4000):
    search = json.loads((art / "search.json").read_text())
    real = wire(d, art)
    logs = art / "traces"
    logs.mkdir(exist_ok=True)
    history = art / "validation.json"
    results = {}
    all_outside = {}
    exe = lambda m: d / "bin" / ("release-dst-" + m + ".test")
    for m in MODES:
        mask = search["plans"][m]["mask"]
        results[m] = {}
        all_outside[m] = {}
        for p in PROTOS:
            key = m + "-" + p
            unit = train(p, m)
            core = grid(p, m)
            seeds = [seed(p, m, k) for k in range(first, first + n)]
            cases = unit + core + seeds
            ids = {c["id"] for c in cases}
            if len(ids) != len(cases):
                raise ValueError("duplicate schedules")
            begin = time.monotonic()
            outcomes = collections.Counter()
            dif = collections.Counter()
            tot = [0, 0]
            dig = hashlib.sha256()
            digest_out = set()
            evidence = logs / (key + ".jsonl.gz")
            with gzip.GzipFile(str(evidence), mode="wb", compresslevel=5, mtime=0) as stream:
                for pos in range(0, len(cases), chunk):
                    chunk_cases = cases[pos : pos + chunk]
                    tmp = d / "validation" / key / str(pos)
                    a = batch(d, exe("original"), tmp / "base", chunk_cases)
                    b = batch(d, exe(m), tmp / "static", chunk_cases)
                    # Re-run every case through the compiled search program as an independent build check.
                    r = batch(d, d / "bin/search.test", tmp / "dynamic", chunk_cases, [mask])
                    for ix, (sc, u, v, h) in enumerate(zip(chunk_cases, a, b, r, strict=True), pos):
                        if u["id"] != sc["id"] or v["id"] != sc["id"]:
                            raise ValueError("reordered outputs")
                        for sample, key2 in [(u, "base"), (v, "static")]:
                            err = judge(sc, sample, m)
                            if err:
                                save(tmp / "divergence.json", dict(case=sc, row=sample, error=err))
                                raise RuntimeError((key, key2, sc, err))
                        if semantic(u) != semantic(v):
                            raise ValueError("shadow differential mismatch")
                        if {**h, "mask": 0} != v:
                            raise ValueError(
                                ("dynamic/static mismatch", sc, firstdiff(v, {**h, "mask": 0}))
                            )
                        if ix == 0:
                            if (
                                counts(u) != real["original"][p]["vector"]
                                or counts(v) != real[m][p]["vector"]
                            ):
                                raise ValueError("wire vs DST cost")
                        verdict = v["steps"][-1]
                        outcomes[verdict["rpc"] + "." + verdict["code"]] += 1
                        dif[u["calls"] - v["calls"]] += 1
                        tot[0] += u["calls"]
                        tot[1] += v["calls"]
                        sig = pack([sc, u, v])
                        dig.update(sig + b"\n")
                        stream.write(sig + b"\n")
                        digest_out.add(hashlib.sha256(semantic(v).encode()).digest())
            results[m][p] = dict(
                pairs=len(cases),
                train=len(unit),
                grid=len(core),
                seeds=n,
                first=first,
                outcomes=dict(outcomes),
                saved_calls=dict(dif),
                base_calls=tot[0],
                candidate_calls=tot[1],
                distinct_effect_traces=len(digest_out),
                divergences=0,
                dynamic_differences=0,
                sha256_uncompressed=dig.hexdigest(),
                seconds=round(time.monotonic() - begin, 3),
            )
            extra = challenges(p)
            q = d / "validation" / key / "challenges"
            base = batch(d, exe("original"), q / "base", extra, keep=True)
            cand = batch(d, exe(m), q / "static", extra, keep=True)
            all_outside[m][p] = [
                dict(
                    case=sc,
                    base=a,
                    candidate=b,
                    base_violation=judge(sc, a, m, True),
                    candidate_violation=judge(sc, b, m, True),
                )
                for sc, a, b in zip(extra, base, cand, strict=True)
            ]
            print(
                key, "pairs", len(cases), "delta", dict(dif), "sec", results[m][p]["seconds"], flush=True
            )
            save(history, results)
            save(art / "outside.json", all_outside)
    return results
