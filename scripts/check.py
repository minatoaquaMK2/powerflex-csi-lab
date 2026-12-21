"""Check the published copy offline. Requires Python 3.12+ and Git."""
import os
import subprocess as sp
import sys
import tarfile
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
if not __debug__:
    raise RuntimeError("Run without -O")


def files(folder):
    return {f.relative_to(folder): f.read_bytes() for f in folder.rglob("*")
            if f.is_file() and f.name != ".DS_Store" and "__pycache__" not in f.parts}


with tempfile.TemporaryDirectory() as temp:
    with tarfile.open(root / "powerflex-go/upstream/csi-powerflex-ce06b859.tar.gz") as archive:
        assert archive.pax_headers["comment"] == "ce06b85937171dc7e6a99e7ac58d9e5bb1865ef6"
        archive.extractall(temp, filter="data")
    src = Path(temp) / "csi-powerflex"
    sp.run(["git", "apply", root / "powerflex-open/patches/r3.patch"], cwd=src,
           env=dict(os.environ, GIT_CEILING_DIRECTORIES=temp), check=True)
    assert files(src) == files(root / "driver"), "published driver differs from baseline + R3"
for a,b in [("go","powerflex-go/PowerFlex-Go.html"), ("projection","projection/PowerFlex-CSI-Lab.html")]:
    assert (root / "docs" / (a + ".html")).read_bytes() == (root / b).read_bytes()
for args in (["powerflex-go/lab.py","audit","--quick"],["powerflex-open/audit.py"],
             ["powerflex-open/test_loop.py"],["scripts/site_data.py","--check"]):
    sp.run([sys.executable, *args], cwd=root, check=True)
print("PASS: release tree, both harnesses, recorded agent loop, reports and data")
