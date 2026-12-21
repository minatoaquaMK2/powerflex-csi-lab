"""Independent performance companion. No changes to the original suite."""

import os, sys, shutil, json, gzip, hashlib, random, statistics as st, subprocess as sp, argparse
from pathlib import Path

R = Path(__file__).resolve().parent
H = R.parent / "powerflex-go"
D = Path(os.environ.get("PF_WORK", R.parent / "pf-next")).resolve()
sys.path.insert(0, str(H))
from lab import setup_environment, prep_if_missing
from runner.build import clean_source, execute
from runner.prepare import run
from verify.packages import linux_env
from verify.gate import verify_patch


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def lock():
    for f in (H / "SHA256SUMS", R / "lock.sha256"):
        if (
            f.parent == H
            and sha(f) != "052bf6bb5134dc68d639808acc547d8708f1f55b019c4095d175d4ddde3f1960"
        ):
            raise ValueError("harness changed")
        for line in f.read_text().splitlines():
            digest, name = line.split(None, 1)
            if sha(f.parent / name) != digest:
                raise ValueError(name)


def init():
    lock()
    setup_environment(D)
    prep_if_missing(D)


def build(tag, patch):
    if patch:
        verify_patch(D, patch)
    with clean_source(D, patch) as src:
        svc = src / "service"
        for f in (H / "harness/lab_test.go", R / "probe_test.go"):
            shutil.copyfile(f, svc / f.name)
        stream = (H / "harness/stream_test.go").read_text()
        needle = "started := time.Now()"
        if stream.count(needle) != 1:
            raise ValueError("stream changed")
        stream = stream.replace(
            needle,
            'n, errN := strconv.Atoi(os.Getenv("PF_N")); labMust(errN); for _, dir := range dirs { openPopulate(dir,n) }; '
            + needle,
        )
        (svc / "stream_test.go").write_text(stream)
        binary = D / "bin" / ("open-" + tag + ".test")
        binary.parent.mkdir(exist_ok=True)
        run(
            "go",
            "test",
            "-mod=readonly",
            "-modfile=" + str(D / "build/release.mod"),
            "-p=4",
            "-ldflags=-s -w",
            "-c",
            "-tags=pfstream",
            "-o",
            binary,
            "./service",
            cwd=src,
            env=linux_env(),
        )
        return binary


def plan(mode):
    if mode == "profile":
        return [(0, 256, 0, 600)]
    if mode == "scan":
        return [
            (0, n, info, k) for n, k in [(1, 120), (32, 60), (256, 30), (1024, 12)] for info in [0, 1]
        ]
    if mode == "trial":
        return [(i, n, info, k) for i in range(6) for n, k in [(1, 120), (256, 25)] for info in [0, 1]]
    if mode == "confirm":
        return [
            (i, n, info, k)
            for i in range(16)
            for n, k in [(1, 120), (32, 60), (256, 30), (1024, 12)]
            for info in [0, 1]
        ]
    if mode == "stream":
        return [(i, n, 0, 0) for i in range(16) for n in (1, 256, -1)]
    raise ValueError(mode)


def order(mode, pair):
    for i, n, info, k in plan(mode):
        for tag in ["ref"] if not pair else (["ref", "new"] if i % 2 == 0 else ["new", "ref"]):
            yield i, n, info, k, tag


def measure(mode, dest, patch, vs=None):
    init()
    dest = dest.resolve()
    pair = patch is not None
    bins = {"ref": build("ref", vs)}
    if pair:
        bins["new"] = build("new", patch)
    script = []

    def add(tag, test, extra="", flags=""):
        script.append(
            f'PF_TAG={tag} {extra} "$PF_IN/{tag}.test" -test.run "^{test}$" -test.v {flags} >>"$PF_OUT/probe.log" 2>&1'
        )

    for tag in bins:
        add(tag, "TestOpenOracle")
    for i, n, info, k, tag in order(mode, pair):
        if mode == "stream":
            add(
                tag,
                "TestPFStream",
                f"PF_N={max(n, 1)} PF_PROTO={'sdc' if n > 0 else 'nvme'} PF_BLOCK={i} PF_DELAY=0",
            )
        else:
            add(
                tag,
                "TestOpenPublish",
                f"PF_N={n} PF_INFO={info} PF_ROUNDS={k}",
                '-test.cpuprofile="$PF_OUT/cpu.pprof"' if mode == "profile" else "",
            )
    execute(
        D, bins["ref"], dest, "\n".join(script), binaries={tag + ".test": v for tag, v in bins.items()}
    )
    if mode == "profile":
        with (dest / "profile.txt").open("w") as w:
            sp.run(
                [
                    "go",
                    "tool",
                    "pprof",
                    "-top",
                    "-cum",
                    "-nodecount=60",
                    bins["ref"],
                    dest / "cpu.pprof",
                ],
                stdout=w,
                check=True,
            )
    if mode == "stream":
        with (
            (dest / "stream.jsonl").open("rb") as f,
            gzip.open(dest / "stream.jsonl.gz", "wb", compresslevel=2) as g,
        ):
            shutil.copyfileobj(f, g)
        (dest / "stream.jsonl").unlink()
    meta = dict(
        mode=mode,
        ref=sha(vs) if vs else "original",
        new=sha(patch) if patch else None,
        lock=sha(R / "lock.sha256"),
    )
    (dest / "meta.json").write_text(json.dumps(meta, indent=2))
    return analyze(dest)


def analyze(dest):
    meta = json.loads((dest / "meta.json").read_text())
    mode = meta["mode"]
    pair = bool(meta["new"])
    cells = {}
    stream = mode == "stream"
    if stream:
        gold = json.loads(gzip.decompress((H / "results/warm.json.gz").read_bytes()))["original"]
        f = gzip.open(dest / "stream.jsonl.gz", "rt")
    else:
        f = (dest / "samples.jsonl").open()
    with f:
        for (i, n, info, k, tag), line in zip(order(mode, pair), f, strict=True):
            r = json.loads(line)
            if r["tag"] != tag:
                raise ValueError("order")
            if stream:
                p = "sdc" if n > 0 else "nvme"
                if (r["block"], r["protocol"], r["delay_us"], len(r["volumes"])) != (i, p, 0, 64):
                    raise ValueError("stream header")
                if r["ns"] < sum(x["ns"] for x in r["volumes"]):
                    raise ValueError("batch clock")
                times = []
                for x, y in zip(r["volumes"], [v for v in gold if v["protocol"] == p], strict=True):
                    x["protocol"] = p
                    if x.pop("ns") < sum(t["ns"] for t in x["steps"]):
                        raise ValueError("clock")
                    times.append(x["steps"][-1]["ns"])
                    for t in x["steps"]:
                        if t["ns"] <= 0:
                            raise ValueError("rpc")
                        t["ns"] = 0
                    if x != y:
                        raise ValueError(("trace", tag, i, n, x["index"]))
                metrics = dict(vol_s=64e9 / r["ns"], P_us=st.median(times) / 1000)
                key = p + str(max(n, 1))
            else:
                if (r["n"], int(r["info"]), len(r["times"])) != (n, info, k) or min(r["times"]) <= 0:
                    raise ValueError("samples")
                metrics = dict(
                    P_us=st.median(r["times"]) / 1000, bytes=r["bytes"] / k, allocs=r["allocs"] / k
                )
                key = str(n) + ("-info" if info else "-fatal")
            cells.setdefault(key, {}).setdefault(tag, []).append(metrics)
    result = {}
    for key, rows in cells.items():
        result[key] = {}
        for metric in rows["ref"][0]:
            a = [r[metric] for r in rows["ref"]]
            v = dict(blocks=len(a), ref=round(st.median(a), 3))
            if pair:
                b = [r[metric] for r in rows["new"]]
                gains = [
                    100 * (y / x - 1 if metric == "vol_s" else 1 - y / x)
                    for x, y in zip(a, b, strict=True)
                ]
                rand = random.Random(405)
                boot = sorted(st.median(rand.choices(gains, k=len(a))) for _ in range(5000))
                v.update(
                    new=round(st.median(b), 3),
                    gain=round(st.median(gains), 2),
                    ci=[round(boot[j], 2) for j in (125, 4874)],
                )
            result[key][metric] = v
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["scan", "profile", "trial", "confirm", "stream", "recheck"])
    ap.add_argument("dest", type=Path)
    ap.add_argument("patch", nargs="?", type=lambda v: Path(v).resolve())
    ap.add_argument("--vs", type=lambda v: Path(v).resolve())
    a = ap.parse_args()
    if a.mode == "recheck":
        lock()
        r = analyze(a.dest)
        if r != json.loads((a.dest / "summary.json").read_text()):
            raise ValueError("summary mismatch")
    else:
        r = measure(a.mode, a.dest, a.patch, a.vs)
        (a.dest / "summary.json").write_text(json.dumps(r, indent=2))
    for key, x in r.items():
        print(key, x)
