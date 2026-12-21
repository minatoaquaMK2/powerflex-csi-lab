"""Install the Alpine Git executable and the two libraries from the ISO into the throwaway initramfs."""

import hashlib
import subprocess as sp


def git_tools(vm, fs, iso):
    apk = vm / "git.apk"
    if not apk.exists():
        sp.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "2",
                "https://dl-cdn.alpinelinux.org/alpine/v3.22/main/aarch64/git-2.49.1-r0.apk",
                "-o",
                apk,
            ],
            check=True,
        )
    if (
        hashlib.sha256(apk.read_bytes()).hexdigest()
        != "9d27f0e5e57b234e6d6a8a2b635ba82286e1dd441ea26c280aba4c8e416b4f60"
    ):
        raise ValueError("Git package digest mismatch")
    tool = fs / "bin/git"
    tool.write_bytes(sp.check_output(["tar", "-xOf", apk, "usr/bin/git"]))
    tool.chmod(0o755)
    for package, lib, soname in [
        ("pcre2-10.46-r1", "libpcre2-8.so.0.14.0", "libpcre2-8.so.0"),
        ("zlib-1.3.2-r1", "libz.so.1.3.2", "libz.so.1"),
    ]:
        data = sp.check_output(["tar", "-xOf", iso, "apks/aarch64/" + package + ".apk"])
        buf = sp.check_output(["tar", "-xOf", "-", "usr/lib/" + lib], input=data)
        (fs / "lib" / soname).write_bytes(buf)
    link = fs / "lib/libc.musl-aarch64.so.1"
    if not link.exists():
        link.symlink_to("ld-musl-aarch64.so.1")
