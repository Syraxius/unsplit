#!/usr/bin/env python3
"""Deploy Windows and Linux, then test shared capacity on a fresh QEMU fixture."""
import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import build
import fixture
from fixture import require
import flat
import lab
import media
from native.verify import check_ntfs, check_refusal, verify

HERE = build.HERE / "native"
ALPINE = "2d7f46af9b7e86ad64ebeba3fe9b75b62dd5b259e708afb2ab21268f627696e5"
USR = Path(os.environ.get("FIRMWARE_USR", "/usr"))
DISK = Path("disk.raw")
ESP = f"{DISK}@@{fixture.GUARD + 2048 * fixture.SECTOR}"


def prepare(args, *, persistent=False):
    lab.verify_inputs(args)
    with args.alpine.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == ALPINE, "unexpected Alpine root")
    build.build(args.sdk, args.wdk)
    media.run("x86_64-w64-mingw32-gcc-posix", "-std=c11", "-Wall", "-Werror",
              "-O2", HERE / "meter.c", "-o", "meter.exe")
    media.run("bash", HERE / "mkinitrd.sh", args.modules, args.alpine)
    shutil.copyfile(USR / "lib/systemd/boot/efi/systemd-bootx64.efi", "bootx64.efi")
    shutil.copyfile(args.kernel, "vmlinuz")
    media.extract(args.iso, keep_install=True)
    stage = Path("full")
    stage.mkdir()
    wim = stage / "install.wim"
    Path("media/sources/install.wim").rename(wim)
    media.run("wimextract", wim, "1", "/Windows/System32/config/SYSTEM", "--dest-dir=full")
    media.register_filter(stage)
    startup = HERE / ("installed.cmd" if persistent else "desktop.cmd")
    (stage / "desktop.cmd").write_text(startup.read_text(), newline="\r\n")
    shutil.copyfile(HERE / "audit.xml", stage / "audit.xml")
    media.run("wimupdate", wim, "1", script="""\
add full/updated.hive /Windows/System32/config/SYSTEM
add unsplit.sys /Windows/System32/drivers/unsplit.sys
add full/audit.xml /Windows/Panther/Unattend.xml
add check.exe /Unsplit/check.exe
add meter.exe /Unsplit/meter.exe
add full/desktop.cmd "/ProgramData/Microsoft/Windows/Start Menu/Programs/Startup/Unsplit.cmd"
""")
    media.usb("blank")
    # Keep Windows filesystem creation and deployment inside Windows PE.
    # The modified WIM exceeds FAT32's maximum file size.
    media.run("wimsplit", wim, "install.swm", "3200")
    stick = media.usb("prepare", desktop=True)
    media.run("mcopy", "-i", stick, *sorted(Path(".").glob("install*.swm")), "::/")
    if persistent:
        media.usb("maintenance", startup_file=HERE / "maintenance.cmd")
        return
    media.usb("check-volume", startup_file=HERE / "check-volume.cmd")
    for name in ("pressure", "release"):
        usb = media.usb(name, startup_file=HERE / "pressure.cmd")
        media.run("mcopy", "-i", usb, "meter.exe", "::/")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*lab.HASHES, "alpine", "kernel", "modules"):
        parser.add_argument(name, type=lambda value: Path(value).resolve(strict=True))
    return parser.parse_args()


def boot(stage, usb=False, *, interactive=False, supervise=None):
    """Only this private SATA fixture and, for PE, a private boot stick."""
    print(f"Starting {stage}", flush=True)
    folder = Path(stage)
    if not usb:
        folder.mkdir()
    fw = USR / "share"
    shutil.copyfile(fw / "OVMF/OVMF_VARS_4M.fd", folder / "vars.fd")
    command = [
        "qemu-system-x86_64", "-nodefaults", "-machine", "q35,accel=kvm",
        "-cpu", "host", "-smp", "4,sockets=1,cores=4,threads=1", "-m", "6144",
        "-display", "gtk" if interactive else "none", "-nic", "none", "-L", str(fw / "qemu"),
        "-device", f"VGA,romfile={fw}/seabios/vgabios-stdvga.bin",
        "-serial", f"file:{stage}/serial.txt", "-monitor", "unix:mon,server,nowait",
        "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={fw}/OVMF/OVMF_CODE_4M.fd",
        "-drive", f"if=pflash,format=raw,unit=1,file={stage}/vars.fd",
        "-chardev", "socket,id=tpm,path=tpm.sock", "-tpmdev", "emulator,id=tpm0,chardev=tpm",
        "-device", "tpm-tis,tpmdev=tpm0",
        "-device", "qemu-xhci", "-device", "usb-tablet",
        "-drive", f"if=none,id=target,file={DISK},format=raw,discard=ignore",
        "-device", "ide-hd,bus=ide.0,drive=target,model=UNSPLITLAB,serial=UNSPLIT-TEST-0001",
    ]
    # The minimal Linux initrd has the built-in PS/2 keyboard driver only.
    # A USB keyboard would capture QEMU's keystrokes before they reach tty1.
    if stage != "linux-shell":
        command += ["-device", "usb-kbd"]
    stick = folder / "usb.raw"
    if usb:
        command += ["-drive", f"if=none,id=setup,file={stick},format=raw",
                    "-device", "usb-storage,drive=setup,bootindex=1,removable=on"]
    if stage.startswith("linux"):
        command.append("-no-reboot")
    Path("tpm").mkdir(exist_ok=True)
    with subprocess.Popen(["swtpm", "socket", "--tpm2", "--tpmstate", "dir=tpm",
                           "--ctrl", "type=unixio,path=tpm.sock", "--terminate"]) as tpm:
        try:
            for _ in range(100):
                if Path("tpm.sock").is_socket() or tpm.poll() is not None:
                    break
                time.sleep(.05)
            require(tpm.poll() is None and Path("tpm.sock").is_socket(), "TPM unavailable")
            if supervise is None:
                subprocess.run(command, timeout=None if interactive else 900, check=True)
            else:
                supervise(command, folder / "serial.txt", interactive)
        finally:
            if tpm.poll() is None:
                tpm.terminate()
            tpm.wait(timeout=10)
            Path("tpm.sock").unlink(missing_ok=True)
    if usb:
        report = subprocess.check_output(["mtype", "-i", stick, "::/report.txt"],
                                         text=True, errors="replace")
        print("\n".join(line.rstrip() for line in report.splitlines()
                        if line.strip() and not line.startswith("Progress:")), flush=True)
        check = "blank" if stage == "blank" else "readback"
        require(f"PASS {check}" in report.splitlines() and
                f"DONE {stage}" in report.splitlines(), f"{stage} failed")
        return report
    return (folder / "serial.txt").read_text(errors="replace")


def deploy():
    fixture.create(DISK)
    boot("blank", usb=True)
    fixture.guards(DISK)
    layout = fixture.gpt(DISK)
    offset, length = flat.ntfs_region(DISK)
    require((offset, length) == (329728 * 512, 167473152 * 512), "wrong NTFS region")
    report = boot("prepare", usb=True)
    require("PASS deployment" in report.splitlines(), "Windows deployment or CHKDSK failed")
    check_ntfs(report, "prepare")
    fixture.guards(DISK)
    require(fixture.gpt(DISK) == layout, "partition change during deployment")
    flat.mirror(DISK)
    return layout, flat.edges(DISK)


def install_loader():
    Path("unsplit.conf").write_text(
        "title Unsplit Linux\nlinux /vmlinuz\ninitrd /initrd\n"
        "options console=ttyS0,115200 quiet loglevel=4 panic=-1\n")
    media.run("mmd", "-i", ESP, "::/loader", "::/loader/entries")
    media.run("mcopy", "-o", "-i", ESP, "bootx64.efi", "::/EFI/Boot/bootx64.efi")
    media.run("mcopy", "-i", ESP, "unsplit.conf", "::/loader/entries/")
    media.run("mcopy", "-i", ESP, "vmlinuz", "initrd", "::/")


def select(entry):
    # Equivalent to selecting a menu entry. No disk translation in the VMM.
    Path("loader.conf").write_text(f"default {entry}\ntimeout 1\neditor no\n")
    media.run("mcopy", "-o", "-i", ESP, "loader.conf", "::/loader/loader.conf")


def cycle():
    layout, guards = deploy()

    def checked(stage, usb=False):
        try:
            return boot(stage, usb)
        finally:
            require(flat.edges(DISK) == guards, "outer GPT or guard bytes changed")
            require(fixture.gpt(DISK) == layout, "inner GPT changed")

    checked("windows1")
    install_loader()
    for n in (2, 3, 4):
        if n == 4:
            checked("pressure", usb=True)
        select("unsplit.conf")
        log = checked(f"linux{n}")
        print(log[log.find("view: "):] if "view: " in log else log, flush=True)
        require(f"PASS Linux {n}" in log.splitlines(), f"Linux {n} failed")
        if n == 4:
            checked("release", usb=True)
        select("auto-windows")
        checked(f"windows{n}")
    check_ntfs(checked("check-volume", usb=True), "check-volume")


def collect():
    flat.extract_volume(DISK)
    windows = {}
    for n in range(1, 5):
        log = subprocess.check_output(["ntfscat", "ntfs.img", f"/Unsplit/W{n}.LOG"],
                                      text=True, errors="replace")
        print(f"Windows {n}\n{log}")
        windows[n] = log
    linux = {n: Path(f"linux{n}/serial.txt").read_text(errors="replace") for n in (2, 3, 4)}
    reports = [subprocess.check_output(["mtype", "-i", f"{name}/usb.raw", "::/report.txt"],
                                       text=True, errors="replace") for name in ("pressure", "release")]
    verify(windows, linux, *reports)


def test_hibernation_marker():
    """Inject a synthetic hibernation header into the offline inspection copy."""
    offset, length = flat.ntfs_region(DISK)
    Path("header").write_bytes(b"hibr" + bytes(4092))
    media.run("ntfscp", "ntfs.img", "header", "/hiberfil.sys")
    folder = Path("refusal")
    folder.mkdir()
    with DISK.open("rb") as src, open("ntfs.img", "rb") as volume, \
            (folder / DISK).open("xb") as dst:
        size = DISK.stat().st_size
        dst.truncate(size)
        flat.copy_region(src.fileno(), dst.fileno(), 0, 0, offset)
        flat.copy_region(volume.fileno(), dst.fileno(), 0, offset, length)
        tail = offset + length
        flat.copy_region(src.fileno(), dst.fileno(), tail, tail, size - tail)
    with contextlib.chdir(folder):
        select("unsplit.conf")
        guards, layout = flat.edges(DISK), fixture.gpt(DISK)
        log = boot("linux-hibernated")
        check_refusal(log)
        require(flat.edges(DISK) == guards and fixture.gpt(DISK) == layout, "refusal changed GPT")
        print("PASS synthetic hibernation header rejected before mount (probe status 14)")


def main():
    args = arguments()
    require(os.geteuid() != 0, "Run the lab as a regular user")
    require(os.access("/dev/kvm", os.R_OK | os.W_OK), "This lab needs KVM access")
    require(args.kernel.is_file() and args.modules.is_dir(), "kernel or module tree missing")
    with tempfile.TemporaryDirectory(prefix="unsplit-native-") as work, contextlib.chdir(work):
        prepare(args)
        cycle()
        collect()
        test_hibernation_marker()


if __name__ == "__main__":
    main()
