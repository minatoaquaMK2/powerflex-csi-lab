"""Black-box lower bound from gRPC traces only. No edit grammar, Epochs,
candidate result, policy names or target request counts are inputs.
"""

import gzip
import json
from collections import defaultdict

from .cases import PROTOS
from .evaluate import save
from .formal import check, tlaset
from .rpc import observe


def cost_problem(trials, allow_outage):
    normal = trials["normal"]

    def effects(x):
        return (observe(x["steps"]), x["durableVolume"])

    sequence = [(s["stage"], q) for s in normal["steps"] for q in s["http"]]
    groups = defaultdict(list)
    write = []
    location = {}
    for i, (rpc, q) in enumerate(sequence, 1):
        if q["method"] == "POST":
            write.append(q["path"])
            continue
        if q["method"] != "GET":
            raise ValueError("unknown verb")
        key = rpc + " " + q["path"]
        groups[key].append(i)
        location[i] = (key, len(groups[key]))
    if len(set(write)) != 2:
        raise ValueError("two effects required")
    rows = []
    covered = set()
    for name, x in sorted(trials.items()):
        pos = x["at"]
        if pos not in location or name.endswith("-ack"):
            continue
        if x["injected"] > 1 and not allow_outage:
            continue
        # Confirm the initial sequence through the affected request, including
        # the stage. Local fixtures differ only by the scheduled 503 response.
        actual = [(s["stage"], q) for s in x["steps"] for q in s["http"]]
        signature = lambda e: (e[0], e[1]["method"], e[1]["path"], e[1].get("body"))
        if list(map(signature, sequence[:pos])) != list(map(signature, actual[:pos])):
            raise ValueError("not a common prefix")
        if (
            any(a != b for a, b in zip(actual[: pos - 1], sequence[: pos - 1]))
            or actual[pos - 1][1]["status"] != 503
        ):
            raise ValueError("response drift before injection")
        key, j = location[pos]
        rows.append(
            dict(
                case=name,
                chain_index=pos,
                group=key,
                ordinal=j,
                bad_responses=x["injected"],
                distinguishes=effects(normal) != effects(x),
            )
        )
        covered.add(pos)
    if covered != set(location):
        raise ValueError("missing fault slot")
    groups = dict(groups)
    requirements = {
        k: max([z["ordinal"] for z in rows if z["group"] == k and z["distinguishes"]] + [0])
        for k in groups
    }
    witness = [i for k, indices in groups.items() for i in indices[: requirements[k]]]
    return dict(
        reads=len(location),
        writes=write,
        groups=groups,
        experiments=rows,
        multiplicity=requirements,
        witness=witness,
        lower=len(witness) + len(write),
    )


def derive(raw):
    return {
        label: {p: cost_problem(raw["original"][p], allow) for p in PROTOS}
        for label, allow in [("one_503", False), ("including_exhaustion", True)]
    }


def model(jar, art):
    data = derive(json.loads(gzip.decompress((art / "rpc.json.gz").read_bytes())))
    terms = []
    n = 0
    for key, x in data.items():
        for p, record in x.items():
            groups = record["groups"]
            sites = sorted(i for indices in groups.values() for i in indices)
            n += 2 ** len(sites)
            cuts = [
                "[group |-> " + tlaset(groups[v["group"]]) + ",ordinal |-> " + str(v["ordinal"]) + "]"
                for v in record["experiments"]
                if v["distinguishes"]
            ]
            terms.append(
                '[label |-> "'
                + key
                + "_"
                + p
                + '", sites |-> '
                + tlaset(sites)
                + ", witness |-> "
                + tlaset(record["witness"])
                + ", requirements |-> {"
                + ", ".join(cuts)
                + "}]"
            )
    text = "---------------------------- MODULE Sensitivity ----------------------------\n"
    text += "Measurements == {\n" + ",\n".join(terms) + "\n}\n" + "=" * 76 + "\n"
    spec = art / "tlc/Sensitivity.tla"
    spec.write_text(text)
    _, result = check(
        jar, art, "OrdinalBound", "ordinal", "INVARIANT Admissible", files={spec.name: spec}
    )
    if result["distinct"] != n:
        raise ValueError("TLC subset coverage")
    data["check"] = result
    save(art / "ordinal.json", data)
    return data
