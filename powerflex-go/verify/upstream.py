"""Run both unmodified upstream entry points even if one fails."""

import json
import re
import time

from agent.rewrite import KEYS, bit, edit, names
from runner.build import compile_test, digest, execute

COMMANDS = r"""set +e
"$PF_IN/service.test" -test.v -test.timeout=15m -test.run '^TestFeatures$' >"$HOME/features.log" 2>&1
a=$?
cp "$HOME/features.log" "$PF_OUT/features.log" || exit 3
"$PF_IN/service.test" -test.v -test.timeout=10m -test.skip '^TestFeatures$' >"$HOME/unit.log" 2>&1
b=$?
cp "$HOME/unit.log" "$PF_OUT/unit.log" || exit 3
echo "$a $b" >"$PF_OUT/status.txt"
exit 0"""


def summary(h):
    text = lambda k: re.sub(r"\x1b\[[0-9;]*m", "", (h / k).read_text(errors="replace"))
    feat, unit = text("features.log"), text("unit.log")
    status = list(map(int, (h / "status.txt").read_text().split()))

    def stat(key):
        hits = re.findall(r"^(\d+) " + key + r" \((.*?)\)", feat, re.M)
        if not hits:
            return {}
        n, counts = hits[-1]
        return dict(total=int(n), **{s: int(v) for v, s in re.findall(r"(\d+) (\w+)", counts)})

    tests = lambda k: re.findall(r"^--- " + k + r": ([^ ]+) ", unit, re.M)
    skipped = tests("SKIP")
    failtext = feat.split("--- Failed steps:")[-1] if "--- Failed steps:" in feat else ""
    failures = [x[:180] for x in re.findall(r"^\s+Scenario(?: Outline)?: (.*)$", failtext, re.M)]
    result = {
        "status": status,
        "scenarios": stat("scenarios"),
        "steps": stat("steps"),
        "unit_pass": len(tests("PASS")),
        "unit_skips": skipped,
        "unit_fail": tests("FAIL"),
        "failed_scenarios": failures[:32],
    }
    result["pass"] = (
        status == [0, 0]
        and result["scenarios"].get("passed") == result["scenarios"].get("total") == 842
        and result["steps"].get("passed") == 5994
        and result["unit_pass"] == 763
        and len(skipped) == 3
    )
    if not result["pass"] and not (result["unit_fail"] or result["failed_scenarios"]):
        raise RuntimeError("unclassified suite failure " + str(h))
    return result


def suite(d, folder, tag, mask, patch=None):
    start = time.monotonic()
    if mask and not patch:
        patch = folder / "generated" / (tag + ".patch")
        patch.parent.mkdir(parents=True, exist_ok=True)
        patch.write_text(edit(d / "orig", mask))
    binary = compile_test(d, "upstream-" + tag, patch, upstream=True)
    h = execute(d, binary, folder / tag, COMMANDS)
    res = summary(h)
    res.update(
        name=tag,
        mask=mask,
        edits=names(mask),
        patch_sha256=digest(patch) if patch else None,
        elapsed_s=round(time.monotonic() - start, 3),
    )
    (h / "summary.json").write_text(json.dumps(res, indent=2) + "\n")
    return res


def ablations(d, folder):
    for key, mask in (
        [("original", 0)] + [(x, bit(x)) for x in KEYS] + [("delete-all", 2 ** len(KEYS) - 1)]
    ):
        result = suite(d, folder, key, mask)
        print(key, result["pass"], result["unit_pass"], result["scenarios"], flush=True)
