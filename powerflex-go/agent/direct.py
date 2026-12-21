"""An escalation when request deletion is forbidden. Retain every list
operation. Compare typed fields directly instead of reflection, and test
whether there is any useful time improvement under the strict contract.
"""

import argparse
import contextlib
import difflib
import io
import json
import subprocess as sp
from pathlib import Path

from runner.prepare import ROOT, digest, run
from telemetry import scale
from verify.evaluate import save
from verify.gate import gate

from .rewrite import once

RULE = {
    "size": 1024,
    "minimum_paired_pct": 5.0,
    "bootstrap_low_gt": 0.0,
    "stock_bootstrap_high_gte": 0.0,
    "preserve_all_requests": True,
}


def edit(src):
    files = ("service.go", "publisher.go")
    manifest = json.loads((ROOT / "runner/source.json").read_text())
    base = []
    for file in files:
        path = src / "service" / file
        if run("git", "hash-object", path, cwd=src, capture=True) != next(
            v["git_blob"] for v in manifest.values() if v["path"] == "service/" + file
        ):
            raise ValueError("source changed")
        base.append(path.read_text())
    s, p = base
    k = "func (s *service) getSDCID("
    at = s.index(k)
    # Preserve the documentation on getSDCID by placing the new method
    # immediately after it. Keep getSDCIPs on the original SDK implementation.
    end = s.index("\n}", at) + 2
    part = once(
        s[at:end],
        's.systems[systemID].FindSdc("SdcGUID", sdcGUID)',
        "s.lookupHostEntry(systemID,sdcGUID,true)",
    )
    part = once(part, "return id.Sdc.ID, nil", "return id.ID, nil")
    part += """

// lookupHostEntry keeps separate gateway reads for GUID and name.
// Preserve the SDK's first-match, case-sensitive comparison and miss error.
func (s *service) lookupHostEntry(systemID, value string, byGUID bool) (*siotypes.Sdc,error) {
    hosts, err := s.systems[systemID].GetSdc()
    if err!=nil{return nil,err}
    for i:=range hosts{
        entry:=&hosts[i]
        if (byGUID && entry.SdcGUID==value) || (!byGUID && entry.Name==value){
            return entry,nil
        }
    }
    return nil,fmt.Errorf("Couldn't find SDC")
}"""
    s = s[:at] + part + s[end:]
    a = 's.systems[systemID].FindSdc("Name", nodeID)'
    s = once(s, a, "s.lookupHostEntry(systemID,nodeID,false)")
    p = once(
        p,
        'p.svc.systems[systemID].FindSdc("Name", nodeID)',
        "p.svc.lookupHostEntry(systemID,nodeID,false)",
    )
    if s.count("nvmeHost.Sdc.") != 2 or p.count("nvmeHost.Sdc.") != 3:
        raise ValueError("unrecognized code")
    lines = []
    for f, source, changed in zip(files, base, (s, p)):
        out = sp.check_output(["gofmt"], input=changed.replace("nvmeHost.Sdc.", "nvmeHost."), text=True)
        formatted = source.split("\n)\n", 1)[0] + "\n)\n" + out.split("\n)\n", 1)[1]
        lines.extend(
            difflib.unified_diff(
                source.splitlines(True), formatted.splitlines(True), "a/service/" + f, "b/service/" + f
            )
        )
    return "".join(lines)


def decide(data):
    focus = data[str(RULE["size"])]
    return (
        focus["paired_reduction_pct"] >= RULE["minimum_paired_pct"]
        and focus["interval"][0] > RULE["bootstrap_low_gt"]
        and data["11"]["interval"][1] >= RULE["stock_bootstrap_high_gte"]
    )


def check(d, art, jar):
    dest = art / "direct"
    dest.mkdir(parents=True)
    save(dest / "rule.json", RULE)
    patch = dest / "patches/direct.patch"
    patch.parent.mkdir()
    patch.write_text(edit(d / "orig"))
    options = argparse.Namespace(
        work=d, mode="exact_slots", patch=patch, seeds=2000, deep=True, upstream=True, jar=jar
    )
    result = io.StringIO()
    with contextlib.redirect_stdout(result):
        gate(options)
    verdict = json.loads(result.getvalue())
    h = Path(verdict.pop("directory"))
    save(dest / "gate.json", verdict)
    print("correctness", verdict, flush=True)
    if not (
        verdict["accepted"]
        and verdict["totals"] == verdict["baseline"]
        and verdict["upstream"]
        and not verdict["grpc"]["waived"]
    ):
        raise ValueError("strict correctness gate did not pass")
    for name in ("custom/summary.json", "grpc-summary.json", "tlc/proposal.txt", "tlc/proposal.cfg"):
        (dest / Path(name).name).write_bytes((h / name).read_bytes())
    data = scale.run(d, dest, blocks=40, reps=8, direct=True)
    decision = {"keep": decide(data), "patch_sha256": digest(patch), "rule": RULE}
    save(dest / "decision.json", decision)
    print("performance", data, decision, flush=True)
    return decision
