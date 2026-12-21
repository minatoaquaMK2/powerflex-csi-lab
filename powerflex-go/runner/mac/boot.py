"""Offline Linux guest for Apple Silicon. Local scratch inputs and outputs only."""

import gzip
import hashlib
import shutil
import struct
import subprocess as sp
from pathlib import Path

HERE = Path(__file__).resolve().parent
ISO = "alpine-virt-3.22.8-aarch64.iso"
SHA = "dd3cec79d32a726d40bace8fc97c2d04f58d7da9dd9084e62a817ed6228181b7"
BASE = "https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/aarch64/"


def prepare_guest(vm):
    vm.mkdir(exist_ok=True, parents=True)
    iso = vm / ISO
    if not iso.is_file():
        sp.run(["curl", "--fail", "--location", "--retry", "2", BASE + ISO, "-o", iso], check=True)
    if hashlib.sha256(iso.read_bytes()).hexdigest() != SHA:
        raise ValueError("Alpine ISO changed")
    b = sp.check_output(["tar", "-xOf", iso, "boot/vmlinuz-virt"])
    ram = vm / "alpine.initramfs"
    ram.write_bytes(sp.check_output(["tar", "-xOf", iso, "boot/initramfs-virt"]))
    off, n = struct.unpack_from("<II", b, 8)
    image = gzip.decompress(b[off : off + n])
    if image[56:60] != b"ARMd":
        raise ValueError("not arm64")
    (vm / "Image").write_bytes(image)
    fs = vm / "rootfs"
    fs.mkdir(exist_ok=True)
    sp.run(
        [
            "tar",
            "-xf",
            ram,
            "bin/busybox",
            "lib/ld-musl-aarch64.so.1",
            "lib/modules/*/kernel/fs/fuse/*",
            "lib/modules/*/kernel/net/core/failover.ko",
            "lib/modules/*/kernel/drivers/net/net_failover.ko",
            "lib/modules/*/kernel/drivers/net/virtio_net.ko",
        ],
        cwd=fs,
        check=True,
    )
    from .git_guest import git_tools

    git_tools(vm, fs, iso)
    if not (fs / "bin/sh").exists():
        (fs / "bin/sh").symlink_to("busybox")
    (fs / "dev").mkdir(exist_ok=True)
    shutil.copyfile(HERE / "init", fs / "init")
    (fs / "init").chmod(0o755)
    with (vm / "init.cpio").open("wb") as f:
        sp.run(
            ["cpio", "-oH", "newc"],
            cwd=fs,
            input=sp.check_output(["find", "."], cwd=fs),
            stdout=f,
            check=True,
        )
    sp.run(
        [
            "clang",
            "-O2",
            "-fobjc-arc",
            "-framework",
            "Virtualization",
            "-framework",
            "Foundation",
            "-o",
            "guest",
            HERE / "Guest.m",
        ],
        cwd=vm,
        check=True,
    )
    sp.run(["codesign", "-s", "-", "--entitlements", HERE / "vz.plist", "guest"], cwd=vm, check=True)


def guest(vm, inp, out, timeout=1800):
    if not (vm / "guest").is_file():
        prepare_guest(vm)
    with (out / "guest.log").open("wb") as fd:
        sp.run(
            [vm / "guest", vm / "Image", vm / "init.cpio", inp, out],
            cwd=vm,
            stdout=fd,
            stderr=sp.STDOUT,
            timeout=timeout,
            check=True,
        )
    if not (out / "exit.txt").is_file() or (out / "exit.txt").read_text().strip() != "0":
        raise RuntimeError("Linux guest test failed, inspect " + str(out))
