"""Stress tests outside v1. Witnesses can invalidate all candidates."""

from runner.build import compile_test, execute, json

from .cases import MODES, PROTOS
from .evaluate import save


def probe(d, art):
    data = {}
    for tag in ["original", *MODES, "pool_fault"]:
        patch = None if tag == "original" else art / "patches" / (tag + ".patch")
        b = compile_test(d, "edge-" + tag, patch, dst=True, edge=True)
        dest = execute(
            d,
            b,
            d / "edge" / tag,
            '"$PF_IN/service.test" -test.run "^TestPFEdge$" -test.v >"$PF_OUT/go.log" 2>&1',
        )
        z = {p: {} for p in PROTOS}
        for r in map(json.loads, (dest / "edge.jsonl").read_text().splitlines()):
            z[r["p"]][r["fault"]] = r
        for p, unit in z.items():
            if not (
                unit["before"]["violation"]
                and unit["after"]["violation"]
                and not unit["checked"]["violation"]
                and unit["checked"]["stopped"]
                and unit["after"]["extraRead"] == unit["healthy"]["extraRead"]
                and not unit["healthy"]["violation"]
            ):
                raise ValueError("owner challenge not discriminating")
        data[tag] = z
    s = data["original"]["nvme"]["secondList"]["trace"]["steps"][-1]
    if s["code"] != "NotFound" or s["maps"] != 0:
        raise ValueError("baseline did not observe injected outage")
    for tag in list(MODES) + ["pool_fault"]:
        s = data[tag]["nvme"]["secondList"]["trace"]["steps"][-1]
        if s["code"] != "OK" or s["maps"] != 1:
            raise ValueError("second lookup not eliminated")
    save(art / "edge.json", data)
    return data
