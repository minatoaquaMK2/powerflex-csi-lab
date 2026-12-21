"""Check evidence and web data. --execute also replays sources and upstream tests, not clocks."""

import argparse
import importlib
import json
import subprocess as sp
import sys
import tempfile
from pathlib import Path

from boundeval.audit import audit
from boundeval.cover import powerflex
from boundeval.model import require
from boundeval.runner import BASE, apply, extract, read, worker, upstream, COUNT, SEED, hashfile


def replay(r, folder):
    case = importlib.import_module("cases." + r["case"])
    variants = [(folder, r["baseline"])]
    variants.extend((folder / ("r" + str(t["round"])), t["observed"]) for t in r["trials"])
    for d, obs in variants:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "repo"
            extract(case, src)
            if d != folder:
                apply(src, case, d / "proposal.patch")
            require(
                worker(src, r["case"], "trace") == read(d / "traces.json.gz"), "source trace changed"
            )
            if obs["valid"]:
                require(worker(src, r["case"], "holdout", SEED, COUNT) is None, "holdout failed")
                require(upstream(src, case) == obs["upstream"], "upstream")
    print("fresh execution matched", folder.name, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--update-page", action="store_true")
    args = ap.parse_args()
    require(__debug__, "Run without -O")
    sp.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=BASE, check=True)
    rdir = BASE / "results"
    reports = {}
    for key in ("graph", "files", "volatile", "stream", "stream_time"):
        d = rdir / key
        r = audit(d, True)
        reports[key] = r
        if args.execute:
            replay(r, d)
    require(
        hashfile(rdir / "files/review.patch") == hashfile(rdir / "volatile/r1/proposal.patch"),
        "not the same proposal",
    )
    require(reports["volatile"]["trials"][0]["decision"] == "reject-contract", "temporal negative")
    require(reports["files"]["trials"][0]["decision"] == "reject-contract", "fault negative")
    if args.execute:
        from boundary import check

        require(check() == read(rdir / "boundary.json"), "boundary behavior")
    if (BASE.parent / "powerflex-go").exists():
        require(
            powerflex(BASE.parent / "powerflex-go/results") == read(rdir / "powerflex.json"),
            "PowerFlex drift",
        )
    page = BASE.parent / "docs/eval-data.js"
    data = "const evidence = " + json.dumps(reports, ensure_ascii=False, indent=2) + ";\n"
    if args.update_page:
        page.write_text(data)
    if page.parent.exists():
        require(page.read_text() == data, "stale page")
    print("PASS: policies, proof graphs, proposals, traces, negative controls and paired scores")


if __name__ == "__main__":
    main()
