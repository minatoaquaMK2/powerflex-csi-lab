"""Additional race detector check, reusing the frozen actor schedules."""

import sys, json
from pathlib import Path
import bench as b
from runner.race import tools, PROTOS, train, compile_test, execute


def race(patch, out):
    b.init()
    b.verify_patch(b.D, patch)
    extra, libs = tools(b.D)
    pre = '"$PF_IN/ld-linux-aarch64.so.1" --library-path "$PF_IN" ' if libs else ""
    cs = [c for p in PROTOS for c in train(p, "guarded")]
    cs.append(cs[0])
    binary = compile_test(b.D, "open-race", patch, dst=True, actors=True, race_env=extra)
    cmd = (
        pre
        + '"$PF_IN/service.test" -test.v -test.run "^TestPF(Actors|Wire|DST)$" >"$PF_OUT/trace.log" 2>&1'
    )
    execute(
        b.D,
        binary,
        out,
        cmd,
        files={"plan.json": json.dumps(dict(cases=cs, masks=[0], keep=False))},
        binaries=libs,
    )
    log = (out / "trace.log").read_text()
    if log.count("--- PASS: TestPF") < 3 or "DATA RACE" in log:
        raise ValueError("race test failed")
    stats = {k: len((out / (k + ".jsonl")).read_text().splitlines()) for k in ("actors", "wire", "dst")}
    stats.update(patch_sha256=b.sha(patch), race_reports=0)
    (out / "summary.json").write_text(json.dumps(stats, indent=2))
    print(stats)


if __name__ == "__main__":
    race(*[Path(a).resolve() for a in sys.argv[1:]])
