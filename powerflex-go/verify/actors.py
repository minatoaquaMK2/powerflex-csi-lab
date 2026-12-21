"""Independent two-contender oracle. Initial and final codes are distinct obligations."""

import json

from runner.build import compile_test, execute

from .cases import MODES, PROTOS
from .evaluate import save


def expects(order, same, ambiguous, weak):
    # The second occurrence of each actor is its write slot.
    w = sorted((order.rindex(str(i)), i) for i in (0, 1))
    t, winner = w[0]
    loser = 1 - winner
    conflict = order.index(str(loser)) < t
    second_commits = weak and conflict
    owner = 0 if same else (loser if second_commits else winner)
    code = ["", ""]
    code[winner] = "Internal" if ambiguous else "OK"
    code[loser] = (
        ("OK" if second_commits else "Internal")
        if conflict
        else ("OK" if same else "FailedPrecondition")
    )
    retry = ["OK" if same or owner == i else "FailedPrecondition" for i in (0, 1)]
    events = [
        ch + (".read" if order.index(ch) == j else ".write" if order.index(ch) < t else ".return")
        for j, ch in enumerate(order)
    ]
    return dict(
        events=events,
        first=code,
        retry=retry,
        tries=1 + int(conflict),
        writes=1 + int(second_commits),
        owner=owner,
    )


def run(d, art):
    data = {}
    summaries = {}
    for tag in ["original", *MODES, "pool_fault"]:
        patch = None if tag == "original" else art / "patches" / (tag + ".patch")
        b = compile_test(d, "actors-" + tag, patch, dst=True, actors=True)
        command = '"$PF_IN/service.test" -test.v -test.run "^TestPFActors$" >"$PF_OUT/go.log" 2>&1'
        dest = execute(d, b, d / "actors" / tag, command)
        trace = (dest / "actors.jsonl").read_bytes()
        repeat = execute(d, b, d / "actors" / (tag + "-repeat"), command)
        if (repeat / "actors.jsonl").read_bytes() != trace:
            raise ValueError("nondeterministic contender trace")
        rows = [json.loads(l) for l in trace.splitlines()]
        if len({(r["protocol"], r["order"], r["same"], r["ambiguous"], r["weak"]) for r in rows}) != 96:
            raise ValueError("schedule coverage")
        for row in rows:
            exp = expects(row["order"], row["same"], row["ambiguous"], row["weak"])
            if any(v != row[k] for k, v in exp.items()):
                raise ValueError((row, exp))
        if tag != "original":
            for a, r in zip(data["original"], rows, strict=True):
                if any(v != r[k] for k, v in a.items() if k != "calls"):
                    raise ValueError((a, r))
        data[tag] = rows
        summaries[tag] = dict(
            total=len(rows),
            replay_identical=True,
            strong=sum(not z["weak"] for z in rows),
            strong_extra=sum(not z["weak"] and z["writes"] > 1 for z in rows),
            weak=sum(z["weak"] for z in rows),
            weak_extra=sum(z["weak"] and z["writes"] > 1 for z in rows),
            distinct_double_ok=sum(
                z["weak"] and not z["same"] and z["first"] == ["OK", "OK"] for z in rows
            ),
            calls_by_protocol={
                p: sum(sum(z["calls"]) for z in rows if not z["weak"] and z["protocol"] == p)
                for p in PROTOS
            },
        )
        print(tag, summaries[tag], flush=True)
    save(art / "actors.json", data)
    save(art / "contention.json", summaries)
    return summaries


def model(jar, art):
    from .formal import check

    raw = json.loads((art / "actors.json").read_text())
    # Calls differ. After dropping performance counters these histories have
    # identical outcomes for every static program; double-check before dedup.
    clean = lambda r: [{k: v for k, v in x.items() if k != "calls"} for x in r]
    go = clean(raw["original"])
    if not all(clean(v) == go for v in raw.values()):
        raise RuntimeError("actor history disagreement")
    case = art / "tlc/actor-outcomes.json"
    save(case, go)
    res = {}
    for tag, mode, inv, bad in [
        ("atomic", "FALSE", "OneWrite SingleWinner Covered", ""),
        ("weak", "TRUE", "Covered", ""),
        ("double", "TRUE", "OneWrite", "OneWrite"),
        ("conflict", "TRUE", "SingleWinner", "SingleWinner"),
    ]:
        _, res[tag] = check(
            jar,
            art,
            "Contenders",
            "actors-" + tag,
            "CONSTANT Weak = " + mode + "\nINVARIANT " + inv,
            negative=bad,
            files={"actors.json": case},
        )
    save(art / "model-actors.json", res)
    return res
