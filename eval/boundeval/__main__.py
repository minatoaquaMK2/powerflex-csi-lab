import argparse
import sys
from pathlib import Path

from .audit import audit
from .cover import cover, powerflex
from .formal import check
from .model import compact, evaluate, require, solve, verify
from .runner import BASE, read, run, save


def main():
    p = argparse.ArgumentParser(prog="python -m boundeval")
    sub = p.add_subparsers(dest="cmd", required=True)
    trial = sub.add_parser("run")
    trial.add_argument("case")
    trial.add_argument("out", type=Path)
    trial.add_argument("--patch", type=Path)
    trial.add_argument("--rounds", type=int, default=4)
    trial.add_argument("--tlc", action="store_true")
    trial.add_argument("--goal", choices=["probes", "time"], default="probes")
    trial.add_argument(
        "--agent", nargs=argparse.REMAINDER, help="trusted local adapter plus arguments, last"
    )
    for name in ["audit", "tlc"]:
        z = sub.add_parser(name)
        z.add_argument("out", type=Path)
        if name == "audit":
            z.add_argument("--require-tlc", action="store_true")
    z = sub.add_parser("solve")
    z.add_argument("contract", type=Path)
    z.add_argument("--traces", type=Path)
    z.add_argument("--certificate", type=Path)
    sub.add_parser("cover").add_argument("problem", type=Path)
    z = sub.add_parser("powerflex")
    z.add_argument("--results", type=Path, default=BASE.parent / "powerflex-go/results")
    v = p.parse_args()
    if v.cmd == "solve":
        s = read(v.contract)
        proof = solve(s)
        data = dict(lower=verify(s, proof), nodes=len(proof))
        if v.certificate:
            save(v.certificate, proof)
        if v.traces:
            actual = evaluate(s, read(v.traces))
            data["implementation"] = actual
            print(compact(data))
            return int(not actual["valid"])
        print(compact(data))
    elif v.cmd == "cover":
        print(compact(cover(read(v.problem))))
    elif v.cmd == "powerflex":
        print(compact(powerflex(v.results)))
    elif v.cmd == "run":
        require(
            not (v.patch and v.agent) and v.rounds > 0 and v.agent != [],
            "choose one proposer with a positive budget",
        )
        r = run(v.case, v.out, agent=v.agent, rounds=v.rounds, supplied=v.patch, tlc=v.tlc, goal=v.goal)
        audit(v.out, v.tlc)
        return int(r["decision"] not in ("saturated", "review"))
    elif v.cmd == "audit":
        audit(v.out, v.require_tlc)
    elif v.cmd == "tlc":
        check(v.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
