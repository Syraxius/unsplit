#!/usr/bin/env python3
"""Run the Unsplit disk experiment on new images in a private directory."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import build
import fixture
from fixture import require
import flat
import media

HASHES = {
    "iso": "67cec5865eaa037a72ddc633a717a10a2bed50778862267223ddb9c60ef5da68",
    "sdk": "5d31b38205bdd9ac761b4cb39fbbc6b7209b01c11194324afc674d7d119483a0",
    "wdk": "c393d03dfb640b5c92f546b32f6770ef68cd3aaf691956e7d66d8e2c28a1b55e",
}


def boot(stage, disk, usb):
    firmware = Path(os.environ.get("FIRMWARE_USR", "/usr")) / "share"
    variables = Path(stage) / "vars.fd"
    shutil.copyfile(firmware / "OVMF/OVMF_VARS_4M.fd", variables)
    command = [
        "qemu-system-x86_64", "-nodefaults", "-machine", "q35,accel=tcg",
        "-cpu", "Haswell-v4,vendor=GenuineIntel",
        "-smp", "1", "-m", "4096", "-no-reboot", "-display", "none", "-nic", "none",
        "-L", str(firmware / "qemu"), "-device", f"VGA,romfile={firmware}/seabios/vgabios-stdvga.bin",
        "-monitor", f"unix:{stage}/mon,server,nowait",
        "-serial", f"file:{stage}/serial.txt",
        "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={firmware}/OVMF/OVMF_CODE_4M.fd",
        "-drive", f"if=pflash,format=raw,unit=1,file={variables}",
        "-drive", f"if=none,id=target,file={disk},format=raw,discard=ignore",
        "-device", "ide-hd,drive=target,bus=ide.0,model=UNSPLITLAB,serial=UNSPLIT-TEST-0001"
                   + (",bootindex=1" if usb is None else ""),
    ]
    if usb is not None:
        command.extend([
            "-drive", f"if=none,id=setup,file={usb},format=raw",
            "-device", "qemu-xhci", "-device", "usb-storage,drive=setup,bootindex=1,removable=on",
            "-device", "usb-kbd", "-device", "usb-tablet",
        ])
    print(f"Starting {stage}", flush=True)
    try:
        subprocess.run(command, check=True, timeout=1200)
    finally:
        if usb is not None:
            fixture.guards(disk)
    if usb is None:
        return
    report = subprocess.check_output(["mtype", "-i", usb, "::/report.txt"],
                                     text=True, errors="replace")
    print(report, flush=True)
    lines = report.splitlines()
    if stage == "prepare":
        require("PASS readback" in lines and "DONE prepare" in lines, "BCDBoot failed")
        return
    require(f"PASS {stage}" in lines and f"DONE {stage}" in lines, f"{stage} failed")
    if stage != "control":
        require("UNSPLIT-WINPE-MARKER" in lines, "missing NTFS marker")
        return fixture.gpt(disk)


def experiment(args):
    build.build(args.sdk, args.wdk)
    media.extract(args.iso)
    control, disk = Path("control.raw"), Path("disk.raw")
    fixture.create(control)
    fixture.create(disk)
    baseline = media.usb("control")
    setup = media.usb("blank")
    recovery = media.usb("readback")
    # The two guests share no writable files.
    with ThreadPoolExecutor(max_workers=1) as executor:
        reference = executor.submit(boot, "control", control, baseline)
        before = boot("blank", disk, setup)
        reference.result()
    after = boot("readback", disk, recovery)
    require(before == after, "partition identities changed across boots")
    print("PASS Windows Setup PE and WinRE fixed-offset test")
    if args.flat:
        flat.experiment(disk, boot)


def verify_inputs(args):
    for name, digest in HASHES.items():
        path = getattr(args, name)
        require(path.is_file(), f"{path} must be a regular file")
        with path.open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == digest,
                    f"unexpected {name} file, see the Windows lab README")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in HASHES:
        parser.add_argument(name, type=lambda value: Path(value).resolve(strict=True))
    parser.add_argument("--flat", action="store_true", help="also boot WinPE from NTFS")
    args = parser.parse_args()
    require(os.geteuid() != 0, "Run the guest lab as a regular user")
    programs = [
        "7z", "clang-18", "lld-link-18", "x86_64-w64-mingw32-gcc-posix", "openssl",
        "osslsigncode", "wimextract", "wimupdate", "mkfs.fat", "mcopy", "mtype",
        "qemu-system-x86_64",
    ]
    if args.flat:
        programs.extend(("cp", "wimapply", "ntfscat"))
    missing = [name for name in programs if not shutil.which(name)]
    if missing:
        parser.error("Missing programs: " + ", ".join(missing))
    verify_inputs(args)
    with tempfile.TemporaryDirectory(prefix="unsplit-pe-") as work, contextlib.chdir(work):
        experiment(args)


if __name__ == "__main__":
    main()
