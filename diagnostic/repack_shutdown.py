"""Rebuild a trusted trial 09 UKI in an isolated lab with the diagnostic shutdown hook."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from standalone import build, digest, from_trial, run
from trial import HERE, KERNEL_SHA


def extract(efi, dest):
    dest.mkdir()
    # Always name a separate objcopy output so the source stays untouched.
    sections = ("linux", "cmdline", "uname", "osrel", "initrd")
    args = [arg for name in sections for arg in ("--dump-section", f".{name}={dest / name}")]
    run("objcopy", *args, efi, dest / "copy.efi")
    root = dest / "root"
    root.mkdir()
    subprocess.run(["bash", "-eo", "pipefail", "-c",
                    "zstd -qdc ../initrd | cpio -idm --quiet --no-absolute-filenames"],
                   cwd=root, check=True)
    return root


def manifest(root):
    def record(path):
        if path.is_symlink():
            return ("link", os.readlink(path))
        return path.stat().st_mode, digest(path) if path.is_file() else None
    return {item.relative_to(root): record(item) for item in root.rglob("*")}


def repack(trial, expected, output, part):
    esp, mint, loader = from_trial(trial, expected)
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        old, new = base / "old", base / "new"
        root = extract(loader, old)
        if (digest(old / "linux") != KERNEL_SHA or
                digest(root / "init") != digest(HERE / "internal-init") or
                (root / "shutdown").is_symlink() or not (root / "shutdown").is_file()):
            raise ValueError("unexpected kernel or runtime")
        shutil.copyfile(HERE / "internal-shutdown", root / "shutdown")
        subprocess.run(["bash", "-eo", "pipefail", "-c",
                        "find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 | zstd -q -5 -o ../../repacked"],
                       cwd=root, check=True)
        efi = base / "mint-09b.efi"
        run("ukify", "build", "--config=/dev/null", "--no-sign-kernel",
            "--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub", "--linux", old / "linux",
            "--initrd", base / "repacked", "--uname", (old / "uname").read_text(),
            "--cmdline", (old / "cmdline").read_text(), "--os-release", (old / "osrel").read_text(),
            "--output", efi)
        check = extract(efi, new)
        if (manifest(check) != manifest(root) or
                any(digest(old / s) != digest(new / s) for s in ("linux", "uname", "cmdline", "osrel"))):
            raise ValueError("repacked boot files failed readback")
        build(output, esp, mint, efi, digest(efi), part=part, shutdown_diagnostics=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--loader-sha256", required=True)
    parser.add_argument("--esp-partuuid", required=True)
    args = parser.parse_args()
    repack(args.trial, args.loader_sha256, args.output, args.esp_partuuid)
