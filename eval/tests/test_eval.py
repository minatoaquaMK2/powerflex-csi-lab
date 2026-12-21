import itertools
import unittest

from boundeval.audit import replay_policy
from boundeval.cover import cover
from boundeval.model import cube, evaluate, solve, verify
from boundeval.runner import BASE, grade, read, summarize


class DecisionTests(unittest.TestCase):
    def test_every_two_bit_function(self):
        # Independent enumeration: choose one bit, read the other only on nonconstant branches.
        for labels in itertools.product("01", repeat=4):
            s = cube(2, (0, 1), lambda w: labels[2 * w[0] + w[1]])
            options = []
            for q in (0, 1):
                costs = []
                for w in s["worlds"]:
                    group = {t["result"] for t in s["worlds"] if t["answers"][q] == w["answers"][q]}
                    costs.append(0 if len(set(labels)) == 1 else 1 + int(len(group) > 1))
                options.append((sum(costs), max(costs)))
            nodes = solve(s)
            low = verify(s, nodes)
            for i, k in enumerate(("total", "worst")):
                self.assertEqual(low[k], min(c[i] for c in options))
                self.assertEqual(replay_policy(s, nodes, k)[k], low[k])

    def test_distinct_objectives(self):
        s = read(BASE / "examples/fulfillment.json")
        policy = solve(s)
        self.assertEqual(verify(s, policy)["mean"], 1.75)
        self.assertEqual(policy[0]["total_probe"], 0)
        self.assertEqual(policy[0]["worst_probe"], 2)
        self.assertEqual(replay_policy(s, policy, "total")["worst"], 4)

    def test_impossible(self):
        s = cube(1, (0, 1), str)
        s["worlds"][1]["answers"] = [0]
        with self.assertRaisesRegex(ValueError, "unobservable"):
            solve(s)

    def test_bad_certificate(self):
        s = cube(2, (0, 1), str)
        for change in ("missing", "false", "edge", "policy", "orphan"):
            proof = solve(s)
            if change == "missing":
                proof[0]["options"].pop()
            if change == "false":
                proof[0]["total"] -= 1
            if change == "edge":
                proof[0]["options"][0]["children"].reverse()
            if change == "policy":
                proof[0]["worst_probe"] = 100
            if change == "orphan":
                proof.append(proof[-1])
            with self.assertRaises(ValueError):
                verify(s, proof)

    def test_mandatory_consumption(self):
        s = cube(3, [0, 1], lambda w: "ok", ordered=True, must=lambda w: [2])
        self.assertEqual(verify(s, solve(s))["mean"], 3)
        for trace in ([], [2], [0, 1], [0, None, 1, 2]):
            r = evaluate(s, [dict(trace=trace, result="ok")] * 8)
            self.assertFalse(r["valid"])

    def test_oracle_cheating(self):
        s = cube(1, [0, 1], str)
        rows = [dict(trace=[], result=w["result"]) for w in s["worlds"]]
        self.assertIn("hidden", evaluate(s, rows)["counterexample"]["reason"])
        rows[1]["trace"] = [0]
        self.assertFalse(evaluate(s, rows)["valid"])

    def test_weighted_cover(self):
        x = dict(fixed=2, rows=[["both", "a"], ["both", "b"]], prices=dict(both=10, a=2, b=3))
        self.assertEqual(cover(x)["lower"], 7)
        x["rows"].append([])
        with self.assertRaises(ValueError):
            cover(x)

    def test_sign_control(self):
        def scores(a, b):
            return summarize({"x": dict(calls=1, pairs=[[a, b]] * 24)})["x"]

        self.assertEqual(scores(100, 80)["saving_pct"], 20)
        self.assertEqual(grade({"a": scores(100, 80), "b": scores(100, 120)}), "control-regression")
        self.assertEqual(grade({"a": scores(100, 100)}), "no-timing-win")

    def test_state_budget(self):
        with self.assertRaisesRegex(ValueError, "budget"):
            solve(cube(4, [0, 1], str), limit=1)

    def test_regression_trace(self):
        d = BASE / "results/files"
        failure = evaluate(read(d / "contract.json.gz"), read(d / "r1/traces.json.gz"))
        self.assertEqual(failure["counterexample"]["world"]["result"], "io5")
        self.assertEqual(failure["counterexample"]["observed"]["result"], "mixed")


if __name__ == "__main__":
    unittest.main()
