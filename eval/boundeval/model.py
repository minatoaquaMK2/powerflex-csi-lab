"""Finite, deterministic observation contracts. Independent of language or repository."""

import itertools
import json
from collections import defaultdict
from functools import lru_cache


def require(condition, why):
    if not condition:
        raise ValueError(why)


def cube(n, alphabet, oracle, *, ordered=False, must=lambda w: (), cost=1):
    return {
        "cost": [cost] * n,
        "after": [[i - 1] if ordered and i else [] for i in range(n)],
        "worlds": [
            {"answers": list(w), "result": oracle(w), "weight": 1, "must": list(must(w))}
            for w in itertools.product(alphabet, repeat=n)
        ],
    }


def validate(s):
    costs = s["cost"]
    n = len(costs)
    require(
        s["worlds"] and len(s["after"]) == n and all(type(c) == int and c > 0 for c in costs),
        "bad dimensions or costs",
    )
    for q, prev in enumerate(s["after"]):
        require(set(prev) <= set(range(q)), "ids must be topologically sorted")
    for w in s["worlds"]:
        require(
            len(w["answers"]) == n and all(type(v) == int for v in w["answers"]),
            "integer outcomes required",
        )
        require(
            type(w["weight"]) == int and w["weight"] > 0 and set(w["must"]) <= set(range(n)),
            "weight/must",
        )
        require(isinstance(w["result"], str), "canonical string result required")


def solve(s, limit=100000):
    """Two optima: weighted total and minimax. Each legal next probe is represented."""
    validate(s)
    worlds = s["worlds"]
    costs = s["cost"]
    nodes = []

    @lru_cache(None)
    def visit(state, ids):
        require(len(nodes) < limit, "state budget exceeded; no certificate")
        i = len(nodes)
        known = {q for q, v in enumerate(state) if v is not None}
        mass = sum(worlds[k]["weight"] for k in ids)
        terminal = len({worlds[k]["result"] for k in ids}) == 1 and all(
            known.issuperset(worlds[k]["must"]) for k in ids
        )
        row = dict(state=list(state), mass=mass, options=[], total=0, worst=0)
        nodes.append(row)
        if not terminal:
            for q, c in enumerate(costs):
                if q in known or not known.issuperset(s["after"][q]):
                    continue
                parts = defaultdict(list)
                for k in ids:
                    parts[worlds[k]["answers"][q]].append(k)
                children = [
                    visit(state[:q] + (v,) + state[q + 1 :], tuple(part))
                    for v, part in sorted(parts.items())
                ]
                row["options"].append(
                    dict(
                        q=q,
                        children=children,
                        total=c * mass + sum(nodes[j]["total"] for j in children),
                        worst=c + max(nodes[j]["worst"] for j in children),
                    )
                )
            require(row["options"], f"unobservable decision, indistinguishable worlds {ids[:2]}")
            for kind in ["total", "worst"]:
                choice = min(row["options"], key=lambda opt: opt[kind])
                row[kind] = choice[kind]
                row[kind + "_probe"] = choice["q"]
        return i

    visit((None,) * len(costs), tuple(range(len(worlds))))
    return nodes


def verify(s, nodes):
    """Independent certificate reader. Reconstruct the compatible worlds by filtering."""
    validate(s)
    cost = s["cost"]
    require(nodes[0]["state"] == [None] * len(cost), "initial knowledge")
    reached = set()
    todo = [0]
    while todo:
        i = todo.pop()
        if i in reached:
            continue
        reached.add(i)
        node = nodes[i]
        state = node["state"]
        known = {q for q, v in enumerate(state) if v is not None}
        block = [w for w in s["worlds"] if all(w["answers"][q] == state[q] for q in known)]
        mass = sum(w["weight"] for w in block)
        require(mass == node["mass"] and mass > 0, "empty or wrong block")
        stop = all(w["result"] == block[0]["result"] and set(w["must"]) <= known for w in block)
        legal = (
            []
            if stop
            else [q for q in range(len(cost)) if state[q] is None and set(s["after"][q]) <= known]
        )
        opts = node["options"]
        require([o["q"] for o in opts] == legal and (legal or stop), "incomplete action set")
        for o in opts:
            q = o["q"]
            expect = []
            for v in sorted({w["answers"][q] for w in block}):
                t = state.copy()
                t[q] = v
                expect.append(t)
            children = o["children"]
            require(all(type(j) == int and 0 <= j < len(nodes) for j in children), "bad edge")
            require([nodes[j]["state"] for j in children] == expect, "partition")
            todo.extend(children)
            require(
                o["total"] == mass * cost[q] + sum(nodes[j]["total"] for j in children),
                "weighted recurrence",
            )
            require(o["worst"] == cost[q] + max(nodes[j]["worst"] for j in children), "max recurrence")
        for k in ["total", "worst"]:
            require(node[k] == min((o[k] for o in opts), default=0), "not minimum")
            if opts:
                require(
                    any(o[k] == node[k] and o["q"] == node[k + "_probe"] for o in opts),
                    "missing policy",
                )
    require(len(reached) == len(nodes), "unreachable proof fragments")
    return metrics(nodes[0]["total"], nodes[0]["mass"], nodes[0]["worst"])


def metrics(total, mass, worst):
    return dict(total=total, mass=mass, mean=round(total / mass, 6), worst=worst)


def evaluate(s, records):
    """A transcript must induce ONE deterministic strategy, not one lucky path per input."""
    require(len(records) == len(s["worlds"]), "incomplete trace set")
    decisions = {}
    total = 0
    worst = 0
    examples = []
    for i, (w, r) in enumerate(zip(s["worlds"], records, strict=True)):

        def fail(reason):
            return {"valid": False, "counterexample": dict(index=i, world=w, observed=r, reason=reason)}

        if r["result"] != w["result"]:
            return fail("wrong result or effect")
        seen = set()
        path = []
        amount = 0
        if any(type(q) != int or not 0 <= q < len(s["cost"]) for q in r["trace"]):
            return fail("undeclared probe")
        for q in r["trace"] + [None]:
            action = ("stop", r["result"]) if q is None else ("read", q)
            if decisions.setdefault(tuple(path), action) != action:
                return fail("hidden information or nondeterminism")
            if q is None:
                break
            if type(q) != int or not 0 <= q < len(s["cost"]):
                return fail("undeclared probe")
            if not seen.issuperset(s["after"][q]):
                return fail("premature probe")
            path.append((q, w["answers"][q]))
            seen.add(q)
            amount += s["cost"][q]
        if not seen.issuperset(w["must"]):
            return fail("missing mandatory effect")
        total += amount * w["weight"]
        worst = max(worst, amount)
        if len(examples) < 3 and len(path) > len(seen):
            examples.append(i)
    return dict(
        valid=True,
        **metrics(total, sum(w["weight"] for w in s["worlds"]), worst),
        duplicate_examples=examples,
        worlds=len(records),
        prefixes=len(decisions),
    )


def diagnostics(s, records):
    duplicates = late = 0
    for w, r in zip(s["worlds"], records, strict=True):
        seen = set()
        block = s["worlds"]
        for q in r["trace"]:
            if q in seen:
                duplicates += 1
            if all(t["result"] == w["result"] and seen.issuperset(t["must"]) for t in block):
                late += 1
            block = [t for t in block if t["answers"][q] == w["answers"][q]]
            seen.add(q)
    return dict(repeated_probes=duplicates, after_decision=late)


def compact(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
