"""Fresh process per implementation and phase, never import both package versions together."""

import importlib
import json
import random
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    case = importlib.import_module("cases." + sys.argv[1])
    sys.path.insert(0, str(Path.cwd()))
    mode = sys.argv[2]
    if mode == "trace":
        run = case.prepare()
        out = []
        for w in case.spec()["worlds"]:
            result, trace = run(tuple(w["answers"]))
            out.append(dict(result=result, trace=trace))
        print(json.dumps(out))
    elif mode == "holdout":
        seed, count = map(int, sys.argv[3:])
        print(json.dumps(case.holdout(random.Random(seed), count)))
    elif mode == "bench":
        workloads = case.workloads()
        print(json.dumps(list(workloads)), flush=True)
        for command in sys.stdin:
            tag, n = json.loads(command)
            fn = workloads[tag]
            t = time.perf_counter_ns()
            for _ in range(n):
                fn()
            print(time.perf_counter_ns() - t, flush=True)
    else:
        raise ValueError(mode)
