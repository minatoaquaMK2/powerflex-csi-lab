"""Optional race builds. macOS cross-compilation tools stay under the scratch directory."""

import io
import json
import platform
import subprocess as sp
import tarfile

from verify.cases import MODES, PROTOS, train
from verify.evaluate import save

from .build import compile_test, execute
from .prepare import digest, run


def fetch(d, url, sha):
    dest = d / url.split("/")[-1]
    if not dest.exists():
        run("curl", "-fsSL", "--retry", "2", url, "-o", dest, cwd=d)
    if digest(dest) != sha:
        raise ValueError("unexpected package " + str(dest))
    return dest


def tools(d):
    if platform.system() != "Darwin":
        return {}, {}
    base = d / "race"
    base.mkdir(exist_ok=True)
    z = fetch(
        base,
        "https://ziglang.org/download/0.15.2/zig-aarch64-macos-0.15.2.tar.xz",
        "3cc2bab367e185cdfb27501c4b30b1b0653c28d9f73df8dc91488e66ece5fa6b",
    )
    if not (base / "zig-aarch64-macos-0.15.2/zig").exists():
        run("tar", "-xf", z, cwd=base)
    lib = fetch(
        base,
        "https://deb.debian.org/debian/pool/main/g/glibc/libc6_2.41-12+deb13u5_arm64.deb",
        "0966fc3da1a26cc57647c68b5736f791b6e7eb498173a7993f63b6c89b4ed4f5",
    )
    libs = {}
    with tarfile.open(
        fileobj=io.BytesIO(sp.check_output(["tar", "-xOf", lib, "data.tar.xz"])), mode="r:xz"
    ) as f:
        for k in (
            "ld-linux-aarch64.so.1",
            "libc.so.6",
            "libpthread.so.0",
            "libm.so.6",
            "libdl.so.2",
            "librt.so.1",
            "libresolv.so.2",
        ):
            p = base / k
            p.write_bytes(f.extractfile("./usr/lib/aarch64-linux-gnu/" + k).read())
            p.chmod(0o755)
            libs[k] = p
    cc = base / "cc"
    cc.write_text("""#!/bin/sh
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
export ZIG_GLOBAL_CACHE_DIR="$here/global" ZIG_LOCAL_CACHE_DIR="$here/local"
exec "$here/zig-aarch64-macos-0.15.2/zig" cc -target aarch64-linux-gnu -mcpu=generic "$@"
""")
    cc.chmod(0o755)
    return {"CC": str(cc)}, libs


def run_race(d, art):
    extra, libs = tools(d)
    pre = '"$PF_IN/ld-linux-aarch64.so.1" --library-path "$PF_IN" ' if libs else ""
    cs = [c for p in PROTOS for c in train(p, "guarded")]
    cs = cs + [cs[0]]
    stats = {}
    for tag in ["original", *MODES, "pool_fault"]:
        patch = None if tag == "original" else art / "patches" / (tag + ".patch")
        b = compile_test(d, "race-" + tag, patch, dst=True, actors=True, race_env=extra)
        cmd = (
            pre
            + '"$PF_IN/service.test" -test.v -test.run "^TestPF(Actors|Wire|DST)$" >"$PF_OUT/trace.log" 2>&1'
        )
        # The tests run in one process. End with a clean case to restore the mock flags.
        out = execute(
            d,
            b,
            d / "detector" / tag,
            cmd,
            files={"plan.json": json.dumps(dict(cases=cs, masks=[0], keep=False))},
            binaries=libs,
        )
        logs = (out / "trace.log").read_text()
        if logs.count("--- PASS: TestPF") < 3 or "DATA RACE" in logs:
            raise ValueError("incomplete race check")
        stats[tag] = dict(
            race_reports=0,
            actors=len((out / "actors.jsonl").read_text().splitlines()),
            wire=len((out / "wire.jsonl").read_text().splitlines()),
            dst=len((out / "dst.jsonl").read_text().splitlines()),
        )
        save(art / "race.json", stats)
        print(tag, stats[tag], flush=True)
    return stats
