"""Normal-path weighted hitting sets for deadline-qualified witness rows."""

import itertools

from .model import require


def cover(problem):
    prices = problem["prices"]
    require(all(type(x) == int and x > 0 for x in prices.values()), "positive integer costs required")
    rows = [set(x) for x in problem["rows"]]
    require(all(r and r <= prices.keys() for r in rows), "unobservable or unknown query")
    keys = sorted(set().union(*rows))
    require(len(keys) <= 20, "cover budget exceeded")
    best = None
    for n in range(len(keys) + 1):
        for choice in itertools.combinations(keys, n):
            cost = sum(prices[x] for x in choice)
            if (best is None or cost < best[0]) and all(r.intersection(choice) for r in rows):
                best = cost, list(choice)
    return dict(lower=best[0] + problem["fixed"], queries=best[1])


def powerflex(folder):
    from .runner import read

    low = read(folder / "lower.json")
    wire = read(folder / "wire.json")
    results = {}
    for mode, protos in low.items():
        for protocol, row in protos.items():
            task = dict(
                prices={q: 1 for q in row["baseline"] if q not in row["writes"]},
                rows=[w["reads"] for w in row["witnesses"]],
                fixed=len(row["writes"]),
            )
            cert = cover(task)
            actual = wire[mode][protocol]
            calls = sum(len(t["http"]) for t in actual["steps"])
            require(all(set(r).intersection(row["wire"]) for r in task["rows"]), "incomplete witness")
            require(cert["lower"] == calls == actual["sdk"] == row["lower"], "powerflex interval")
            results[mode + "/" + protocol] = dict(**cert, upper=calls)
    return results
