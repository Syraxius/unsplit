"""Linux NTFS3 allocation pattern and Windows PE file-open comparison, in QEMU only."""
import argparse
import contextlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from research.bitlocker import lab
from research.bridge.runner import check_iso, UBUNTU
from research.desktop.desktop import KERNELS

ROOT = Path(__file__).resolve().parents[2]
PE = r"""@echo off
setlocal
wpeinit
set "usb="
set "data="
for %%L in (C D E F G H I J K) do (
 if exist %%L:\REPORT.TAG set "usb=%%L:"
 if exist %%L:\fragment.tag set "data=%%L:"
)
if not defined usb goto end
if not defined data goto end
call :run >%usb%\report.txt 2>&1
:end
wpeutil shutdown
exit /b
:run
dir /a %data%\
fsutil sparse queryflag %data%\scattered.img
echo scattered=%errorlevel%
fsutil sparse queryflag %data%\packed.img
if errorlevel 1 exit /b 1
copy /b %data%\packed.img NUL
if errorlevel 1 exit /b 1
echo PASS Windows opened packed image
"""


def fixture(pairs, ubuntu):
    lab.require(1 <= pairs <= 524288, "specify 1 to 524288 pairs")
    size = (32 if ubuntu else 8) * 1024**3
    with Path("disk.raw").open("xb") as target:
        target.truncate(size)
    lab.run("sfdisk", "--no-reread", "--no-tell-kernel", "disk.raw",
            script=f"label: gpt\n1 : start=2048, size={size // 512 - 4096}, "
                   "type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n")
    if ubuntu:
        check_iso(ubuntu, UBUNTU)
        lab.run("7z", "e", ubuntu, "casper/minimal.squashfs")
        Path("minimal.squashfs").rename("pattern.raw")
    else:
        with Path("pattern.raw").open("xb") as sample:
            for i in range(pairs):
                sample.write((i + 1).to_bytes(4, "little") * 1024)
                sample.seek(4096, 1)
            sample.truncate(6 * 1024**3)
    kernel = "/boot/vmlinuz-" + KERNELS["main"]
    with Path("initrd").open("xb") as out:
        subprocess.run([ROOT / "run.sh", "--build-fragment", kernel, "/lib/modules/" + KERNELS["main"]],
                       stdout=out, check=True)
    args = ["qemu-system-x86_64", "-nodefaults", "-no-reboot", "-machine", "pc,accel=kvm",
            "-cpu", "host", "-m", "4096", "-smp", "2", "-nic", "none", "-monitor", "none",
            "-display", "none", "-serial", "stdio", "-kernel", kernel, "-initrd", "initrd",
            "-append", "quiet console=ttyS0 panic=-1 loglevel=4",
            "-drive", "if=none,id=out,file=disk.raw,format=raw",
            "-device", "virtio-blk-pci,drive=out,serial=BRIDGE-FRAGS",
            "-drive", "if=none,id=pattern,file=pattern.raw,format=raw,readonly=on",
            "-device", "virtio-blk-pci,drive=pattern,serial=BRIDGE-PATTERN"]
    output = subprocess.check_output(args, text=True, timeout=600)
    print(output)
    lab.require("PASS packed image byte comparison" in output.splitlines() and "FAIL" not in output
                and ("TRIMMED " in output) == bool(ubuntu), "Linux packing failed")


def windows(iso):
    lab.run("7z", "x", "-omedia", iso, "efi/*", "boot/*", "bootmgr*", "sources/boot.wim")
    Path("winpeshl.ini").write_text(
        "[LaunchApps]\n%SYSTEMROOT%\\System32\\cmd.exe, /c X:\\Windows\\System32\\check.cmd\n",
        newline="\r\n")
    Path("check.cmd").write_text(PE, newline="\r\n")
    lab.run("wimupdate", "media/sources/boot.wim", "2",
            script="add winpeshl.ini /Windows/System32/winpeshl.ini\n"
                   "add check.cmd /Windows/System32/check.cmd\n")
    Path("media/REPORT.TAG").touch()
    lab.run("mkfs.fat", "-F32", "-n", "USFRAGTEST", "-C", "test.raw", "1572864")
    lab.run("mcopy", "-i", "test.raw", "-s", *sorted(Path("media").iterdir()), "::/")
    shutil.copyfile(lab.OVMF / "OVMF_VARS_4M.ms.fd", "vars.fd")
    Path("tpm").mkdir()
    lab.boot("setup", "test.raw")
    result = lab.receipt("test.raw", "report.txt")
    for line in result.splitlines():
        if line.startswith(("scattered=", "Error ", "PASS Windows ")):
            print(line)
    lab.require("PASS Windows opened packed image" in result.splitlines(), "Windows failed to open packed file")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--pairs", type=int, default=32768)
    variant.add_argument("--ubuntu", type=lambda arg: Path(arg).resolve(strict=True))
    args = parser.parse_args()
    lab.require(os.geteuid() != 0 and os.access("/dev/kvm", os.R_OK | os.W_OK), "ordinary KVM account required")
    iso = args.iso.resolve(strict=True)
    check_iso(iso, lab.ISO)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="unsplit-fragment-") as tmp, contextlib.chdir(tmp):
        fixture(args.pairs, args.ubuntu)
        windows(iso)


if __name__ == "__main__":
    main()
