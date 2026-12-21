"""Verify and unpack the two source snapshots. No compilation or downloads."""

import hashlib
import json
import os
import tarfile
import zipfile

from .prepare import HASHES, PIN, ROOT, run

DRIVER = ROOT / "upstream/csi-powerflex-ce06b859.tar.gz"
SDK = ROOT / "upstream/goscaleio-v1.25.0.zip"


def check():
    checked = 0
    with tarfile.open(DRIVER) as driver, zipfile.ZipFile(SDK) as sdk:
        if driver.pax_headers.get("comment") != PIN:
            raise ValueError("archive revision")
        manifest = json.loads((ROOT / "runner/source.json").read_text())
        for record in manifest.values():
            p = record["path"]
            if "/dell/goscaleio/" in record["url"]:
                b = sdk.read("github.com/dell/goscaleio@v1.25.0/" + p)
            elif "/dell/csi-powerflex/" in record["url"]:
                b = driver.extractfile("csi-powerflex/" + p).read()
            else:
                continue
            if hashlib.sha1(f"blob {len(b)}\0".encode() + b).hexdigest() != record["git_blob"]:
                raise ValueError("snapshot mismatch: " + p)
            checked += 1
        for f in ("go.mod", "go.sum"):
            if hashlib.sha256(driver.extractfile("csi-powerflex/" + f).read()).hexdigest() != HASHES[f]:
                raise ValueError("archive manifest " + f)
    return checked


def extract(d):
    check()
    if d.exists() and any(d.iterdir()):
        raise ValueError("extract requires an empty destination")
    d.mkdir(exist_ok=True, parents=True)
    with tarfile.open(DRIVER) as driver:
        driver.extractall(d, filter="data")
    with zipfile.ZipFile(SDK) as sdk:
        sdk.extractall(d)
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(d.resolve()))
    for p in sorted((ROOT / "patches").glob("*.patch")):
        src = d / "csi-powerflex"
        run("git", "apply", "--check", p, cwd=src, env=env)
        out = run("git", "apply", "--numstat", p, cwd=src, env=env, capture=True)
        if not out:
            raise ValueError("empty patch")
        print(p.name, "OK", len(out.splitlines()), "files")
    print("Pristine source", d / "csi-powerflex")
