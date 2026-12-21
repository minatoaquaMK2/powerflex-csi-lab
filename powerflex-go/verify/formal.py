"""Model checks on schedule choices, cut coverage, actual release traces and negative controls."""

import collections
import itertools
import json
import os
import re
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

from runner.prepare import ROOT, digest

from .cases import MODES, PROTOS
from .evaluate import save


def check(jar, art, module, tag, config, negative="", defect="", files=None):
    logs = art / "tlc"
    logs.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=art) as temp:
        d = Path(temp)
        shutil.copy(ROOT / "contract" / (module + ".tla"), d)
        if module in ("ReadBound", "Protocol"):
            shutil.copy(logs / "Policies.tla", d)
        if files:
            for k, v in files.items():
                shutil.copyfile(v, d / k)
        cfg = "INIT Init\nNEXT Next\n" + config + "\n"
        (d / (module + ".cfg")).write_text(cfg)
        cmd = [
            os.environ.get("JAVA", "java"),
            "-XX:ActiveProcessorCount=3",
            "-XX:+UseParallelGC",
            "-Xmx1152m",
            "-cp",
            str(jar.resolve()),
            "tlc2.TLC",
            "-workers",
            "1",
            "-fp",
            "0",
            "-seed",
            "42",
            module + ".tla",
        ]
        r = sp.run(cmd, cwd=d, stdout=sp.PIPE, stderr=sp.STDOUT, text=True, timeout=300)
        out = (
            r.stdout.replace(str(d), "<model>")
            .replace(str(art), "<results>")
            .replace(str(jar.resolve()), "tla2tools.jar")
        )
    out = re.sub(r"/[^\s()]+/tlc-[0-9]+/", "<builtin>/", out)
    out = re.sub(r"(?m)^(Parsing file )/(?:[^/\n]+/)+([^/\n]+\.tla)$", r"\1<builtin>/\2", out)
    (logs / (tag + ".txt")).write_text(out)
    (logs / (tag + ".cfg")).write_text(cfg)
    counts = re.search(r"([\d,]+) states generated, ([\d,]+) distinct states found", out)
    good = (
        (r.returncode == 0 and "No error has been found" in out)
        if not negative
        else (
            r.returncode != 0
            and "Invariant " + negative + " is violated" in out
            and (not defect or 'defect = "' + defect + '"' in out)
        )
    )
    early = negative and ("is violated by the initial state" in out)
    if not good or not (counts or early):
        raise RuntimeError((tag, r.returncode, out[-1280:]))
    return out, dict(
        module=module,
        expected=negative or "pass",
        detected=negative or "pass",
        defect=defect,
        generated=int(counts[1].replace(",", "")) if counts else None,
        distinct=int(counts[2].replace(",", "")) if counts else None,
    )


def classify(meas):
    """Labels from wire shape, never from the selected edits."""
    sites = []
    write = set()
    for step in meas["steps"]:
        k = step["stage"]
        for call in step["http"]:
            path = call["path"]
            method = call["method"]
            op = None
            if method == "GET":
                if k == "C":
                    if path == "/api/types/StoragePool/instances":
                        op = (
                            "C.resolve"
                            if "C.commit" not in sites
                            else "C.check"
                            if "C.install" in sites
                            else "C.poolName"
                        )
                    if path == "/api/types/System/instances":
                        op = "C.install"
                    if path.startswith("/api/instances/Volume::"):
                        op = "C.tail" if "C.receipt" in sites else "C.receipt"
                if k == "A":
                    if path.endswith("/relationships/Sdc"):
                        op = (
                            "A.publisher"
                            if "A.status" in sites
                            else "A.byName"
                            if "A.guid" in sites
                            else "A.guid"
                        )
                    if path.startswith("/api/instances/Volume::"):
                        op = "A.status"
                if k == "S":
                    if path == "/api/types/Sdt/instances":
                        op = "S.connect" if "S.discovery" in sites else "S.discovery"
                    if path.startswith("/api/instances/Volume::"):
                        op = "S.exists"
                    if path == "/api/types/System/instances":
                        op = "S.registry"
            elif method == "POST":
                if k == "C" and path == "/api/types/Volume/instances":
                    op = "C.commit"
                if k == "A" and path.endswith(("/action/addMappedHost", "/action/addMappedSdc")):
                    op = "A.map"
                write.add(op)
            if op is None or op in sites:
                raise ValueError("Unexpected path in cold success: " + path)
            sites.append(op)
    if write != {"C.commit", "A.map"} or len(sites) != meas["calls"]:
        raise ValueError("effects")
    return sites, write


def tlaset(items):
    return "{" + ",".join(json.dumps(x) for x in sorted(items)) + "}"


def policies(jar, art, tests):
    wire = json.loads((art / "wire.json").read_text())
    text, tests["epochs"] = check(jar, art, "Epochs", "epochs", "INVARIANT Cuts")
    pat = r'<<\s*"W",\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*(\d+),\s*\{([^}]+)\}\s*>>'
    witnesses = collections.defaultdict(list)
    for m, p, e, t, ks in re.findall(pat, text):
        witnesses[m, p].append(dict(change=e, deadline=int(t), reads=re.findall(r'"([^"]+)"', ks)))
    if len(witnesses) != 6:
        raise ValueError("missing profiles")
    data = {}
    plans = []
    bounds = []
    for m, p in itertools.product(MODES, PROTOS):
        proto = "NVMe" if p == "nvme" else "SDC"
        orig, _ = classify(wire["original"][p])
        sites, w = classify(wire[m][p])
        req = sorted(witnesses[m, proto], key=lambda x: (x["deadline"], x["change"]))
        if not req:
            raise ValueError("empty cuts")
        words = sorted(set(orig) - w)
        cuts = [set(x["reads"]) for x in req]

        def covers(reads):
            return all(c.intersection(reads) for c in cuts)

        for n in range(len(words) + 1):
            mins = [x for x in itertools.combinations(words, n) if covers(x)]
            if mins:
                break
        lower = len(mins[0]) + len(w)
        if not covers(set(sites) - w) or lower != len(sites):
            raise RuntimeError("materialized patch misses bound")
        data.setdefault(m, {})[p] = dict(
            witnesses=req,
            necessary_reads=mins[0],
            writes=sorted(w),
            lower=lower,
            wire=sites,
            baseline=orig,
            unique_minimum=len(mins) == 1,
        )
        plans.append('[label |-> "' + m + '",proto |-> "' + proto + '",kept |-> ' + tlaset(sites) + "]")
        bounds.append(
            '[profile |-> "'
            + m
            + '",proto |-> "'
            + proto
            + '",reads |-> '
            + tlaset(words)
            + ",writes |-> "
            + tlaset(w)
            + ",candidate |-> "
            + tlaset(set(sites) - w)
            + ",minimum |-> "
            + str(lower)
            + ",cuts |-> {"
            + ",".join(tlaset(c) for c in cuts)
            + "}]"
        )
    save(art / "lower.json", data)
    (art / "tlc/Policies.tla").write_text(
        "----------------------------- MODULE Policies -----------------------------\n"
        + "Plans == {\n"
        + ",\n".join(plans)
        + "\n}\nBounds == {\n"
        + ",\n".join(bounds)
        + "\n}\n"
        + "=" * 75
        + "\n"
    )
    _, tests["budget"] = check(jar, art, "ReadBound", "budget", "INVARIANT Budget")
    if tests["budget"]["distinct"] != sum(
        2 ** (len(y["baseline"]) - 2) for e in data.values() for y in e.values()
    ):
        raise RuntimeError("subset coverage mismatch")
    defects = {
        "none": "",
        "C.install": "receipt",
        "C.check": "pool",
        "C.tail": "readability",
        "A.status": "blind-map",
        "A.publisher": "stale-host",
        "S.exists": "stage",
        "S.registry": "stage",
        "S.connect": "portal",
        "device": "device",
        "before": "owner",
        "checked": "",
        "after": "owner",
    }
    for fault, msg in defects.items():
        cfg = 'CONSTANT Fault = "' + fault + '"\nINVARIANT Sound Once Order'
        _, tests[fault] = check(jar, art, "Protocol", fault, cfg, "Sound" if msg else "", msg)
    save(art / "model.json", dict(tlc_jar_sha256=digest(jar), runs=tests))
    return data


def expanded(jar, art):
    rows = json.loads((art / "feedback-wire.json").read_text())
    wire = json.loads((art / "wire.json").read_text())
    detail = json.loads((art / "feedback.json").read_text())
    edge = json.loads((art / "edge.json").read_text())
    records = []
    report = {}
    for level in ("pool_fault", "exact_slots"):
        report[level] = {}
        for p in PROTOS:
            proto = "NVMe" if p == "nvme" else "SDC"
            finalists = detail[p]["survivors"]
            if level == "exact_slots" and p == "nvme":
                orig = edge["original"][p]["secondList"]["trace"]["steps"][-1]
                fb = edge["pool_fault"][p]["secondList"]["trace"]["steps"][-1]
                if (orig["code"], orig["maps"]) == (fb["code"], fb["maps"]):
                    raise ValueError("not discriminating")
                finalists = [v for v in finalists if v != detail[p]["winner"]]
            if level == "exact_slots" and finalists != [0]:
                raise ValueError("new plan requires testing")
            measured = rows[p] if level == "pool_fault" else wire["original"][p]
            sites, writes = classify(measured)
            records.append(
                '[proto |-> "'
                + proto
                + '",profile |-> "'
                + level
                + '",reads |-> '
                + tlaset(set(sites) - writes)
                + "]"
            )
            report[level][p] = dict(sites=sites, requests=len(sites), survivors=finalists)
    text = (
        "------------------------------ MODULE Revisions ---------------------------\nChoices == {\n"
        + ",\n".join(records)
        + "\n}\n"
        + "=" * 75
        + "\n"
    )
    path = art / "tlc/Revisions.tla"
    path.write_text(text)
    _, report["check"] = check(
        jar,
        art,
        "FeedbackBound",
        "feedback",
        "INVARIANT Opt",
        files={"Policies.tla": art / "tlc/Policies.tla", "Revisions.tla": path},
    )
    save(art / "feedback-bound.json", report)
    return report
