"""Smoke-test the stdin/diff protocol with previously recorded attempts, no LLM."""

import json
import sys
from pathlib import Path

d = Path(__file__).resolve().parents[1] / "results/files"
task = json.load(sys.stdin)
assert Path(task["report"]["source"]).is_file()
trials = task["report"]["trials"]
if not trials:
    sys.stdout.write((d / "r1/proposal.patch").read_text())
elif len(trials) == 1:
    assert trials[0]["observed"]["counterexample"]["world"]["result"] == "io5"
    assert task["previous"] == [(d / "r1/proposal.patch").read_text()]
    sys.stdout.write((d / "r2/proposal.patch").read_text())
else:
    print("STOP")
