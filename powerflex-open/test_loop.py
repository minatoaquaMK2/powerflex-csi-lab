"""Offline adapter smoke test using recorded proposals. No model or compiler needed."""

import unittest, tempfile, sys, shutil, contextlib, json
from pathlib import Path
from unittest.mock import patch
import loop
import bench as b


class TestAdapter(unittest.TestCase):
    def test_feedback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "out"
            # Execute a real stdin/stdout adapter. Only the costly compiles are stubbed.
            adapter = Path(tmp) / "fixture.py"
            adapter.write_text("""import sys
from pathlib import Path
p=sys.stdin.read()
assert 'getVolumeMapping' in p
if 'control-regression' not in p: tag='r1'
elif '2/attempt.patch' not in p: tag='r2'
else:
 assert 'filepath.EvalSymlinks' in p and 'canonicalSDCID' in p
 tag='r3'
sys.stdout.write((Path(sys.argv[1])/(tag+'.patch')).read_text())
""")
            import subprocess

            real = subprocess.run

            def run(cmd, *args, **kwargs):
                if cmd[1] == b.R / "bench.py":
                    shutil.copytree(b.R / "results" / cmd[2], cmd[3])
                    return subprocess.CompletedProcess(cmd, 0)
                if cmd[1] == b.R / "judge.py":
                    tag = "replication" if "--full" in cmd else "r" + cmd[2].parent.name
                    src = b.R / "results" / tag
                    self.assertEqual(cmd[2].read_bytes(), (src / "proposal.patch").read_bytes())
                    shutil.copytree(src, cmd[3])
                    return subprocess.CompletedProcess(cmd, int(tag == "r1"))
                return real(cmd, *args, **kwargs)

            with (
                patch.object(b, "init", b.lock),
                patch.object(b, "clean_source", lambda d: contextlib.nullcontext(Path(tmp))),
                patch.object(subprocess, "run", run),
            ):
                loop.loop(root, 3, [sys.executable, str(adapter), str(b.R / "patches")])
            history = json.loads((root / "history.json").read_text())
            self.assertEqual(
                [x["leader"] for x in history], [None, "2/attempt.patch", "3/attempt.patch"]
            )
            self.assertEqual(
                (root / "review.patch").read_bytes(), (b.R / "patches/r3.patch").read_bytes()
            )


if __name__ == "__main__":
    unittest.main()
