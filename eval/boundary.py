"""Out-of-contract control: a file advertises a different encoding on its second access."""

import json
import subprocess as sp
import sys
import tempfile
from pathlib import Path

from boundeval.runner import BASE, ENV, apply, extract, require
from cases import files

PROGRAM = """
from boltons.ioutils import MultiFileReader
import json
class Changing:
    visits=0
    def read(self,*a):return b""
    def seek(self,*a):pass
    @property
    def encoding(self):
        self.visits+=1
        return None if self.visits==1 else "utf-8"
f=Changing()
try:result=type(MultiFileReader(f).read()).__name__
except ValueError:result="ValueError"
print(json.dumps(dict(result=result,probes=f.visits)))
"""


def check():
    data = {}
    with tempfile.TemporaryDirectory() as td:
        for tag in ("original", "candidate"):
            d = Path(td) / tag
            extract(files, d)
            if tag == "candidate":
                apply(d, files, BASE / "results/files/review.patch")
            data[tag] = json.loads(sp.check_output([sys.executable, "-c", PROGRAM], env=ENV, cwd=d))
    require(
        data
        == {
            "original": {"result": "ValueError", "probes": 2},
            "candidate": {"result": "bytes", "probes": 1},
        },
        "expected an out-of-model difference",
    )
    return data


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
