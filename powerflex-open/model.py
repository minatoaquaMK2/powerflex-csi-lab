"""Bounded, separate filesystem abstraction. Not part of the frozen score."""

import os, sys, re, subprocess as sp, tempfile, shutil
from pathlib import Path
import bench as b
from lab import jar_check


def check(out):
    out.mkdir(exist_ok=False, parents=True)
    jar = jar_check(Path(os.environ["TLA_JAR"]))
    for policy in ("fresh", "dropBroken", "memoize"):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            shutil.copyfile(b.R / "Lookup.tla", d / "Lookup.tla")
            cfg = f'INIT Init\nNEXT Next\nCONSTANT Policy = "{policy}"\nINVARIANT Equivalent\n'
            (d / "Lookup.cfg").write_text(cfg)
            p = sp.run(
                [
                    os.environ.get("JAVA", "java"),
                    "-XX:ActiveProcessorCount=2",
                    "-Xmx512m",
                    "-cp",
                    str(jar),
                    "tlc2.TLC",
                    "-workers",
                    "1",
                    "-seed",
                    "42",
                    "-fp",
                    "0",
                    "Lookup.tla",
                ],
                cwd=d,
                text=True,
                stdout=sp.PIPE,
                stderr=sp.STDOUT,
                timeout=100,
            )
            s = p.stdout.replace(str(d), "<model>").replace(str(jar), "tla2tools.jar")
            s = re.sub(r"(?m)^(Parsing file )/(?:[^/\n]+/)+([^/\n]+\.tla)$", r"\1<builtin>/\2", s)
            (out / (policy + ".txt")).write_text(s)
            if policy == "fresh":
                ok = p.returncode == 0 and "No error has been found" in s
            else:
                ok = p.returncode != 0 and "Invariant Equivalent is violated" in s
            if not ok:
                raise ValueError(s[-1000:])
            print(policy, s.splitlines()[-4:])


if __name__ == "__main__":
    check(Path(sys.argv[1]))
