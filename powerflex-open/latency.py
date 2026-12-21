"""Out-of-score sensitivity test. Add 2 ms per gateway request, both arms."""

import json, sys, gzip, shutil, statistics, random
from pathlib import Path
import bench as b


def agenda():
    for i in range(8):
        for tag in ["ref", "new"] if i % 2 == 0 else ["new", "ref"]:
            yield i, tag


def check(out):
    gold = [
        x
        for x in json.loads(gzip.decompress((b.H / "results/warm.json.gz").read_bytes()))["original"]
        if x["protocol"] == "sdc"
    ]
    rates = {"ref": [], "new": []}
    with gzip.open(out / "stream.jsonl.gz") as f:
        for line, (i, t) in zip(f, agenda(), strict=True):
            r = json.loads(line)
            if (r["tag"], r["delay_us"], r["protocol"], r["block"]) != (t, 2000, "sdc", i):
                raise ValueError("agenda")
            if r["ns"] < sum(x["ns"] for x in r["volumes"]) or len(r["volumes"]) != 64:
                raise ValueError("clock")
            for x, y in zip(r["volumes"], gold, strict=True):
                x["protocol"] = "sdc"
                if x.pop("ns") < sum(s["ns"] for s in x["steps"]):
                    raise ValueError("clock")
                for s in x["steps"]:
                    s["ns"] = 0
                if x != y:
                    raise ValueError((t, i, x["index"]))
            rates[t].append(64e9 / r["ns"])
    gains = [100 * (y / x - 1) for x, y in zip(rates["ref"], rates["new"], strict=True)]
    med = statistics.median
    rng = random.Random(405)
    boot = sorted(med(rng.choices(gains, k=len(gains))) for _ in range(5000))
    return dict(
        vol_s={k: med(x) for k, x in rates.items()},
        gain=med(gains),
        ci=[boot[125], boot[4874]],
        rates=rates,
    )


def run(patch, out):
    b.init()
    bins = {"ref": b.build("ref", None), "new": b.build("new", patch)}
    script = "\n".join(
        f'PF_BLOCK={i} PF_PROTO=sdc PF_N=256 PF_DELAY=2000 PF_TAG={t} "$PF_IN/{t}.test" -test.run "^TestPFStream$" >>"$PF_OUT/log" 2>&1'
        for i, t in agenda()
    )
    b.execute(b.D, bins["ref"], out, script, binaries={k + ".test": p for k, p in bins.items()})
    with (
        gzip.open(out / "stream.jsonl.gz", "wb", compresslevel=2) as f,
        (out / "stream.jsonl").open("rb") as src,
    ):
        shutil.copyfileobj(src, f)
    (out / "stream.jsonl").unlink()
    r = check(out)
    (out / "summary.json").write_text(json.dumps(r, indent=2))
    (out / "patch.sha256").write_text(b.sha(patch) + "\n")
    print(r)


if __name__ == "__main__":
    run(*[Path(v).resolve() for v in sys.argv[1:]])
