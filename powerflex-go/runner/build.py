"""Build a clean checkout plus one candidate and a separate test-only harness."""

import contextlib
import json
import os
import platform
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

from .mac.boot import guest
from .prepare import PIN, ROOT, digest, run


def dst_mod(d):
    """Two additional functions, no SDK file edits, DST binary only."""
    w = d / "build"
    cache = Path(run("go", "env", "GOMODCACHE", cwd=d / "orig", capture=True))
    sdk = cache / "github.com/dell/goscaleio@v1.25.0"
    dest = w / "goscaleio"
    if not dest.exists():
        shutil.copytree(sdk, dest)
        dest.chmod(0o755)
        (dest / "api").chmod(0o755)
    (dest / "lab_transport.go").write_text("""//go:build pfdst
package goscaleio
import ("net/http"; "github.com/dell/goscaleio/api")
func (c *Client) LabTransport(t http.RoundTripper) {api.LabTransport(c.api,t)}
""")
    (dest / "api/lab_transport.go").write_text("""//go:build pfdst
package api
import "net/http"
func LabTransport(c Client,t http.RoundTripper){c.(*client).http.Transport=t}
""")
    additions = {"lab_transport.go", "api/lab_transport.go"}
    for p in dest.rglob("*"):
        if not p.is_file():
            continue
        rel = str(p.relative_to(dest))
        if rel not in additions and digest(p) != digest(sdk / rel):
            raise ValueError("modified SDK file " + rel)
    mod = w / "dst.mod"
    for ext in ["mod", "sum"]:
        shutil.copyfile(w / ("release." + ext), w / ("dst." + ext))
    run(
        "go",
        "mod",
        "edit",
        f"-modfile={mod}",
        "-replace",
        "github.com/dell/goscaleio=" + str(dest),
        cwd=d / "orig",
    )
    return mod


@contextlib.contextmanager
def clean_source(d, patch=None):
    with tempfile.TemporaryDirectory(dir=d / "build") as tmp:
        src = Path(tmp)
        archive = sp.check_output(["git", "archive", PIN], cwd=d / "orig")
        sp.run(["tar", "-xf", "-"], input=archive, cwd=src, check=True)
        if patch:
            env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(src.parent))
            run("git", "apply", "--check", Path(patch).resolve(), cwd=src, env=env)
            run("git", "apply", Path(patch).resolve(), cwd=src, env=env)
        yield src


def compile_test(
    d,
    name,
    patch=None,
    dst=False,
    search=False,
    upstream=False,
    edge=False,
    bench=False,
    actors=False,
    race_env=None,
    shadow=False,
    scale=False,
    stream=False,
):
    # Each build starts from the pinned tree. No changes made to the checkout.
    d = d.resolve()
    mod = dst_mod(d) if dst else d / "build/release.mod"
    binary = d / "bin" / (name + ".test")
    binary.parent.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        GOOS="linux",
        GOARCH="arm64" if platform.machine() in {"arm64", "aarch64"} else "amd64",
        CGO_ENABLED="0",
        GOWORK="off",
        GOFLAGS="",
    )
    detector = []
    if race_env is not None:
        env.update(race_env)
        env["CGO_ENABLED"] = "1"
        detector = ["-race"]
    tags = ["pfdst"] if dst else []
    if search:
        tags += ["pfsearch"]
    if edge:
        tags += ["pfedge"]
    if bench:
        tags += ["pfbench"]
    if actors:
        tags += ["pfactors"]
    if shadow:
        tags += ["pfshadow"]
    if scale:
        tags += ["pfscale"]
    if stream:
        tags += ["pfstream"]
    if upstream and (dst or search or edge or bench or actors or shadow or scale or stream):
        raise ValueError("test-only instrumentation in release")
    with clean_source(d, patch) as src:
        if not upstream:
            for path in (ROOT / "harness").glob("*_test.go"):
                shutil.copyfile(path, src / "service" / path.name)
        run(
            "go",
            "test",
            *detector,
            "-mod=readonly",
            "-modfile=" + str(mod),
            "-p=4",
            "-ldflags=-s -w",
            "-c",
            "-tags=" + ",".join(tags),
            "-o",
            binary,
            "./service",
            cwd=src,
            env=env,
        )
    return binary


def execute(d, binary, out, commands, files=None, timeout=1800, binaries=None):
    d = d.resolve()
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("nonempty run path " + str(out))
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=d / "build") as tmp:
        inp = Path(tmp)
        shutil.copytree(d / "orig/service", inp / "service")
        try:
            os.link(binary, inp / "service.test")
        except OSError:
            shutil.copyfile(binary, inp / "service.test")
            (inp / "service.test").chmod(0o755)
        for name, binpath in (binaries or {}).items():
            try:
                os.link(binpath, inp / name)
            except OSError:
                shutil.copyfile(binpath, inp / name)
                (inp / name).chmod(0o755)
        if files:
            for k, v in files.items():
                (inp / k).write_text(v)
        (inp / "run.sh").write_text("set -eu\nexport PF_OUT=/out PF_IN=/in\n" + commands + "\n")
        if platform.system() == "Darwin" and platform.machine() == "arm64":
            guest(d / "vz", inp, out, timeout)
        elif platform.system() == "Linux" and os.environ.get("PF_DISPOSABLE_LINUX") == "1":
            # Use only in a disposable Linux container or VM. The original Dell
            # test suite assumes its own filesystem and can bind localhost:6060.
            env = dict(
                os.environ, PF_OUT=str(out), PF_IN=str(inp), HOME=str(inp), TZ="UTC", GOMAXPROCS="4"
            )
            with (out / "guest.log").open("wb") as f:
                sp.run(
                    ["/bin/sh", "-eu", "-c", commands],
                    cwd=inp / "service",
                    env=env,
                    check=True,
                    stdout=f,
                    stderr=sp.STDOUT,
                    timeout=timeout,
                )
            (out / "exit.txt").write_text("0\n")
        else:
            raise RuntimeError(
                "use an Apple Silicon Mac or set PF_DISPOSABLE_LINUX=1 in an isolated Linux test guest"
            )
    return out


WIRE = '"$PF_IN/service.test" -test.run "^TestPFWire$" -test.v >"$PF_OUT/wire.log" 2>&1'
FEATURES = """"$PF_IN/service.test" -test.v -test.timeout=18m -test.run '^TestFeatures$' >"$PF_OUT/features.log" 2>&1
"$PF_IN/service.test" -test.v -test.timeout=18m -test.skip '^TestFeatures$' >"$PF_OUT/unit.log" 2>&1"""
DST = '"$PF_IN/service.test" -test.v -test.timeout=25m -test.run "^TestPFDST$" >"$PF_OUT/dst.log" 2>&1'


def batch(d, binary, out, cases, masks=(0,), keep=False):
    spec = {"cases": cases, "masks": list(masks), "keep": keep}
    execute(d, binary, out, DST, {"plan.json": json.dumps(spec, sort_keys=True)})
    return [json.loads(x) for x in (out / "dst.jsonl").read_text().splitlines()]
