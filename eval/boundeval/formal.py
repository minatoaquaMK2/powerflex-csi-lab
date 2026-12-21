"""Check reachable arithmetic obligations with TLC and require a mutant to fail."""

import os
import re
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

from .model import require, verify
from .runner import BASE, hashfile, read, save


def dag(s, nodes):
    return dict(
        prices=s["cost"],
        nodes=[
            dict(
                depth=sum(x is not None for x in v["state"]),
                mass=v["mass"],
                stop=not v["options"],
                total=v["total"],
                worst=v["worst"],
                options=[
                    dict(o, q=o["q"] + 1, children=[c + 1 for c in o["children"]]) for o in v["options"]
                ],
            )
            for v in nodes
        ],
    )


def check(dest):
    jar = Path(os.environ["TLA_JAR"]).resolve()
    source = read(dest / "contract.json.gz")
    proof = read(dest / "proof.json.gz")
    verify(source, proof)
    table = dag(source, proof)
    for mutate in [False, True]:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp).resolve()
            for ext in ["tla", "cfg"]:
                shutil.copyfile(BASE / "formal" / ("Bellman." + ext), d / ("Bellman." + ext))
            if mutate:
                table["nodes"][0]["total"] += 1
            save(d / "dag.json", table)
            p = sp.run(
                [
                    os.getenv("JAVA", "java"),
                    "-XX:+UseParallelGC",
                    "-XX:ActiveProcessorCount=2",
                    "-Xmx768m",
                    "-cp",
                    jar,
                    "tlc2.TLC",
                    "-workers",
                    "1",
                    "-fp",
                    "0",
                    "-seed",
                    "42",
                    "Bellman.tla",
                ],
                text=True,
                stdout=sp.PIPE,
                stderr=sp.STDOUT,
                cwd=d,
                timeout=150,
            )
            log = p.stdout.replace(str(d), "<model>").replace(str(jar), "tla2tools.jar")
            log = re.sub(r"(?m)^(Parsing file )/(?:[^/\n]+/)+([^/\n]+\.tla)", r"\1<builtin>/\2", log)
            if mutate:
                ok = p.returncode != 0 and "Invariant Bellman is violated" in log
            else:
                match = re.search(r"([\d,]+) distinct states found", log)
                ok = (
                    p.returncode == 0
                    and "No error has been found" in log
                    and match
                    and int(match[1].replace(",", "")) == len(proof)
                )
            require(ok, log[-1500:])
            (dest / ("mutant.txt" if mutate else "tlc.txt")).write_text(log)
    save(
        dest / "formal.json",
        dict(
            jar=hashfile(jar),
            distinct=len(proof),
            mutant="caught",
            proof=hashfile(dest / "proof.json.gz"),
        ),
    )
    print(dest.name, len(proof), "states, Bellman OK, +1 mutant caught")
