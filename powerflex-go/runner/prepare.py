"""Pin CSI source and verify public dependencies in a disposable module context."""

import argparse
import hashlib
import json
import shutil
import subprocess as sp
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "runner"
PIN = "ce06b85937171dc7e6a99e7ac58d9e5bb1865ef6"
ORIGIN = "https://github.com/dell/csi-powerflex.git"
HASHES = {
    "go.mod": "7df89f1445cc9bce04762a1cf4f2c6a05f569cb5c8d699172baea2bd4a91a712",
    "go.sum": "43be448d614d9cc1c4399f183e74e565f7b89662d78c4620862e7d6d9ad55e8a",
    "common.pb.go": "4083ec4c2d0e77935b1bcc780c0248462d928f8cec1033879c36566028364c82",
}


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def check_file(p):
    if digest(p) != HASHES[p.name]:
        raise ValueError("Unexpected source bytes at " + str(p))


def run(*cmd, cwd, capture=False, env=None):
    r = sp.run(list(map(str, cmd)), cwd=cwd, capture_output=capture, env=env, text=True)
    if r.returncode:
        if capture:
            print(r.stderr[-1500:])
        r.check_returncode()
    return r.stdout.strip() if capture else None


def checkout(d):
    src = d / "orig"
    src.mkdir(exist_ok=True, parents=True)
    if not (src / ".git").is_dir():
        if any(src.iterdir()):
            raise ValueError("Expected an empty source path")
        run("git", "init", "-q", cwd=src)
        run("git", "remote", "add", "origin", ORIGIN, cwd=src)
    if sp.call(["git", "cat-file", "-e", PIN], cwd=src, stderr=sp.DEVNULL):
        run("git", "fetch", "--depth=1", "origin", PIN, cwd=src)
    if sp.call(["git", "rev-parse", "--verify", "HEAD"], cwd=src, stdout=sp.DEVNULL, stderr=sp.DEVNULL):
        run("git", "checkout", "--detach", "-q", PIN, cwd=src)
    if run("git", "rev-parse", "HEAD", cwd=src, capture=True) != PIN or run(
        "git", "status", "--porcelain", "--untracked-files=all", cwd=src, capture=True
    ):
        raise ValueError("Dirty or unexpected source. Use a fresh work directory.")
    return src


def prep(d):
    d = d.resolve()
    src = checkout(d)
    for name in ["go.mod", "go.sum"]:
        check_file(src / name)
    work = d / "build"
    work.mkdir(exist_ok=True)
    # Use the public module names from go.mod. Verify published sums with SumDB
    # independently, then require the exact set recorded in the experiment.
    if run("go", "env", "GOSUMDB", cwd=src, capture=True) != "sum.golang.org":
        raise ValueError("Use the Go public checksum database for this reproduction.")
    old = (src / "go.sum").read_text().splitlines()
    expected = (HERE / "dell.upstream.sum").read_text().splitlines()
    public = (HERE / "dell.public.sum").read_text().splitlines()
    if [x for x in old if x.startswith("github.com/dell/")] != expected:
        raise ValueError("Unexpected release checksum entries")
    keys = lambda lines: sorted(" ".join(x.split()[:2]) for x in lines)
    if keys(expected) != keys(public) or len(public) != 24:
        raise ValueError("Dependency version drift")
    shutil.copyfile(src / "go.mod", work / "go.mod")
    modpaths = [x.split()[0] + "@" + x.split()[1] for x in expected if "/go.mod " not in x]
    (work / "go.sum").write_text("")
    run("go", "mod", "download", *modpaths, cwd=work)
    observed = (work / "go.sum").read_text().splitlines()
    if sorted(x for x in observed if x.startswith("github.com/dell/")) != sorted(public):
        raise ValueError("Public module data changed. Investigate before building.")
    mod = work / "release.mod"
    shutil.copyfile(src / "go.mod", mod)
    mod.with_suffix(".sum").write_text(
        "\n".join(sorted([x for x in old if x not in expected] + public)) + "\n"
    )
    run("go", "mod", "download", f"-modfile={mod}", cwd=src)
    run("go", "mod", "verify", f"-modfile={mod}", cwd=src)
    cache = Path(run("go", "env", "GOMODCACHE", cwd=src, capture=True))
    common = cache / "github.com/dell/dell-csi-extensions/common@v1.13.0"
    check_file(common / "common.pb.go")
    target = work / "common"
    target.mkdir(exist_ok=True)
    for name in ["go.mod", "go.sum", "LICENSE", "common.proto"]:
        shutil.copyfile(common / name, target / name)
    # Correct only the varint lengths of FileOptions and go_package in the raw descriptor.
    # runner/proto_check.py independently regenerates the descriptor from the .proto file.
    pb = (common / "common.pb.go").read_bytes()
    pkg = b"github.com/dell/dell-csi-extensions/common"
    match = b"B]Z[" + pkg
    if pb.count(match) != 1:
        raise ValueError("unexpected generator")
    fixed = pb.replace(match, b"B" + bytes([len(pkg) + 2]) + b"Z" + bytes([len(pkg)]) + pkg)
    if len(pb) != len(fixed) or sum(a != b for a, b in zip(pb, fixed)) != 2:
        raise ValueError("descriptor diff")
    (target / "common.pb.go").write_bytes(fixed)
    run(
        "go",
        "mod",
        "edit",
        f"-modfile={mod}",
        "-replace",
        "github.com/dell/dell-csi-extensions/common=" + str(target),
        cwd=src,
    )
    run("go", "mod", "verify", f"-modfile={mod}", cwd=src)
    sdk = cache / "github.com/dell/goscaleio@v1.25.0"
    manifest = json.loads((HERE / "source.json").read_text())
    for f in manifest.values():
        if "/dell/goscaleio/" in f["url"]:
            root = sdk
        elif "/dell/csi-powerflex/" in f["url"]:
            root = src
        else:
            root = cache / "github.com/container-storage-interface/spec@v1.12.0"
        blob = run("git", "hash-object", root / f["path"], cwd=src, capture=True)
        if blob != f["git_blob"]:
            raise ValueError(f["url"])
    meta = {
        "pin": PIN,
        "tree": run("git", "rev-parse", "HEAD^{tree}", cwd=src, capture=True),
        "manifest_files": len(manifest),
        "versions_changed": 0,
        "dell_records": len(public),
        "original": HASHES,
        "generated_descriptor_source_sha256": digest(target / "common.pb.go"),
        "go": run("go", "version", cwd=src, capture=True),
    }
    (work / "provenance.json").write_text(json.dumps(meta, indent=2) + "\n")
    return work


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("directory", type=Path)
    print(prep(ap.parse_args().directory))
