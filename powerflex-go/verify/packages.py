"""Compile the full driver and run offline sibling packages outside service/."""

import os
import platform
import re
import shutil

from runner.build import clean_source, execute
from runner.prepare import PIN, digest, run

from .cases import MODES
from .evaluate import save

PKGS = [
    ".",
    "./core",
    "./core/semver",
    "./k8sutils",
    "./preflight",
    "./provider",
    "./service/collectors",
    "./service/metrics",
]


def linux_env():
    return dict(
        os.environ,
        GOOS="linux",
        GOARCH="arm64" if platform.machine() in {"arm64", "aarch64"} else "amd64",
        CGO_ENABLED="0",
        GOWORK="off",
        GOFLAGS="",
    )


def build_driver(d, src, main):
    # A local absolute replace survives -trimpath in Go module build info.
    # Every clean tree is one level below build/, alongside build/common.
    if (src.parent / "common").resolve() != (d / "build/common").resolve():
        raise ValueError("unexpected relative module layout")
    for ext in ("mod", "sum"):
        shutil.copyfile(d / "build" / ("release." + ext), src / ("pf." + ext))
    env = linux_env()
    run(
        "go",
        "mod",
        "edit",
        "-modfile=pf.mod",
        "-replace",
        "github.com/dell/dell-csi-extensions/common=../common",
        cwd=src,
        env=env,
    )
    run(
        "go",
        "build",
        "-trimpath",
        "-buildvcs=false",
        "-p=4",
        "-mod=readonly",
        "-modfile=pf.mod",
        "-o",
        main,
        ".",
        cwd=src,
        env=env,
    )
    info = run("go", "version", "-m", main, cwd=src, capture=True, env=env)
    if "../common" not in info or str(d) in "\n".join(info.splitlines()[1:]):
        raise ValueError("non-portable Go build metadata")
    (src / "pf.mod").unlink()
    (src / "pf.sum").unlink()


def rebuild(d, art):
    from .evidence import read

    offline = read(art / "offline.json")
    for tag in ["original", *MODES, "pool_fault"]:
        patch = None if tag == "original" else art / "patches" / (tag + ".patch")
        main = d / "bin" / ("portable-" + tag)
        with clean_source(d, patch) as src:
            build_driver(d, src, main)
        offline[tag].update(driver_sha256=digest(main), driver_size=main.stat().st_size)
    return offline


def extra(d, art):
    env = linux_env()
    modarg = "-modfile=" + str(d / "build/release.mod")
    out = {}
    for m in ["original", *MODES, "pool_fault"]:
        patch = None if m == "original" else art / "patches" / (m + ".patch")
        main = d / "bin" / ("full-" + m)
        with clean_source(d, patch) as src:
            build_driver(d, src, main)
            cmds = [
                'mkdir -p "$HOME/checkout"',
                'tar -xof "$PF_IN/driver.tar" -C "$HOME/checkout"',
                'test "$(git -C "$HOME/checkout" log -n1 --format=%H)" = "' + PIN + '"',
            ]
            arc = d / "build" / ("driver-" + m + ".tar")
            # semver's unmodified tests actually run git log -n1 inside this checkout.
            # Include just the pinned revision, without remote configuration.
            gitdir = src / ".git"
            gitdir.mkdir()
            (gitdir / "refs").mkdir()
            (gitdir / "HEAD").write_text(PIN + "\n")
            (gitdir / "shallow").write_text(PIN + "\n")
            shutil.copytree(d / "orig/.git/objects", gitdir / "objects")
            if run("git", "log", "-n1", "--format=%H", cwd=src, capture=True) != PIN:
                raise ValueError("git context")
            run("tar", "-cf", arc, ".", cwd=src)
            bins = {"driver.tar": arc}
            for i, p in enumerate(PKGS):
                name = "offline-" + str(i) + ".test"
                binary = d / "bin" / (m + name)
                run(
                    "go",
                    "test",
                    "-mod=readonly",
                    modarg,
                    "-p=4",
                    "-ldflags=-s -w",
                    "-o",
                    binary,
                    "-c",
                    p,
                    cwd=src,
                    env=env,
                )
                bins[name] = binary
                cmds.append(
                    f'(cd "$HOME/checkout/{p}" && "$PF_IN/{name}" -test.v -test.timeout=180s >"$PF_OUT/{i}.log" 2>&1) || echo "{i} failed"'
                )
            h = execute(d, bins["offline-0.test"], d / "packages" / m, "\n".join(cmds), binaries=bins)
        stats = {}
        for i, p in enumerate(PKGS):
            s = (h / f"{i}.log").read_text(errors="replace")
            stat = lambda t: re.findall(r"^--- " + t + r": (\S+)", s, re.M)
            stats[p] = dict(
                passed=len(stat("PASS")),
                failed=stat("FAIL"),
                skipped=stat("SKIP"),
                ok="PASS" in s.splitlines()
                and not stat("FAIL")
                and "fatal: detected dubious ownership" not in s,
            )
            if p == "./service/metrics":
                x = re.search(r"(\d+) scenarios \(", s)
                if x:
                    stats[p]["scenarios"] = int(x[1])
        out[m] = dict(
            driver_sha256=digest(main),
            driver_size=main.stat().st_size,
            packages=stats,
            platform=env["GOOS"] + "/" + env["GOARCH"],
        )
        save(art / "offline.json", out)
        print(
            m,
            sum(v["passed"] for v in stats.values()),
            [(k, v) for k, v in stats.items() if not v["ok"]],
            flush=True,
        )
    return out
