"""Boot a verified Mint ISO from a disposable NTFS file in QEMU. No physical targets."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import tempfile
import time

MIB = 1024 ** 2
SIZE = 3091660800
SHA = "a081ab202cfda17f6924128dbd2de8b63518ac0531bcfe3f1a1b88097c459bd4"
NAME = "linuxmint-22.3-cinnamon-64bit.iso"
OVMF = Path("/usr/share/OVMF")
# The UUID and casper arguments correspond to the pinned Cinnamon ISO.
GRUB = f"""set timeout=0
set default=0
menuentry 'Try Linux Mint 22.3 (disposable lab)' {{
    search --no-floppy --file --set=host /{NAME}
    loopback live ($host)/{NAME}
    set root=(live)
    set gfxpayload=keep
    linux /casper/vmlinuz boot=casper uuid=6e72f523-dc09-4880-8910-93ffa64401c5 username=mint hostname=mint iso-scan/filename=/{NAME} quiet splash --
    initrd /casper/initrd.lz
}}
"""


def run(*args, **kw):
    subprocess.run(args, stdout=subprocess.DEVNULL, check=True, **kw)


def image(name, mb):
    with open(name, "xb") as file:
        file.truncate(mb * MIB)


def prepare(iso):
    meta = iso.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_size != SIZE:
        raise ValueError("expected the regular Mint 22.3 Cinnamon ISO")
    with iso.open("rb") as source, open(NAME, "xb") as dest:
        shutil.copyfileobj(source, dest, MIB)
    with open(NAME, "rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != SHA:
            raise ValueError("ISO digest mismatch")
    print("PASS Mint checksum", flush=True)
    Path("grub.cfg").write_text(GRUB)
    run("grub-script-check", "grub.cfg")
    run("grub-mkstandalone", "-O", "x86_64-efi", "--locales=", "--fonts=", "--themes=",
        "--modules=normal part_gpt fat ntfs search search_fs_file loopback iso9660 linux",
        "-o", "bootx64.efi", "boot/grub/grub.cfg=grub.cfg")
    image("esp", 96)
    run("mkfs.fat", "-F32", "esp")
    run("mmd", "-i", "esp", "::/EFI", "::/EFI/BOOT")
    run("mcopy", "-i", "esp", "bootx64.efi", "::/EFI/BOOT/BOOTX64.EFI")
    image("ntfs", 4096)
    run("mkntfs", "-F", "-Q", "-s", "512", "-p", str(97 * 2048), "-H", "255", "-S", "63",
        "-L", "LAB", "ntfs")
    run("ntfscp", "ntfs", NAME, "/" + NAME)
    with subprocess.Popen(["ntfscat", "ntfs", "/" + NAME], stdout=subprocess.PIPE) as reader:
        check = hashlib.file_digest(reader.stdout, "sha256").hexdigest()
        if reader.wait() or check != SHA:
            raise ValueError("NTFS copy failed verification")
    print("PASS NTFS file readback", flush=True)
    image("disk", 4194)
    run("sfdisk", "--quiet", "disk", text=True, input="label: gpt\nstart=2048,size=196608,type=U\n"
        "start=198656,size=8388608,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n")
    with open("disk", "r+b") as disk:
        for start, name in [(1, "esp"), (97, "ntfs")]:
            disk.seek(start * MIB)
            with open(name, "rb") as src:
                shutil.copyfileobj(src, disk, MIB)
            os.unlink(name)
    shutil.copyfile(OVMF / "OVMF_VARS_4M.fd", "vars")


def boot(capture):
    cmd = ["qemu-system-x86_64", "-no-user-config", "-no-reboot", "-machine", "q35,accel=kvm",
           "-cpu", "host", "-smp", "4", "-m", "4096", "-nic", "none", "-display", "none",
           "-vga", "std", "-qmp", "unix:qmp,server=on,wait=off",
           "-drive", f"if=pflash,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.fd",
           "-drive", "if=pflash,format=raw,file=vars",
           "-drive", "file=disk,if=none,id=drive,format=raw,snapshot=on",
           "-device", "nvme,serial=LAB,drive=drive,bootindex=1"]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL) as vm, socket.socket(socket.AF_UNIX) as sock:
        try:
            sock.settimeout(12)
            for _ in range(100):
                if vm.poll() is not None:
                    raise RuntimeError("VM exited before startup")
                try:
                    sock.connect("qmp")
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    time.sleep(.1)
            else:
                raise RuntimeError("QEMU monitor unavailable")
            with sock.makefile("rb") as inp:
                if "QMP" not in json.loads(inp.readline()):
                    raise RuntimeError("QMP unavailable")

                def command(name, **args):
                    sock.sendall(json.dumps({"execute": name, "arguments": args}).encode() + b"\n")
                    while True:
                        event = json.loads(inp.readline())
                        if "error" in event:
                            raise RuntimeError(event["error"])
                        if "return" in event:
                            return

                command("qmp_capabilities")
                last = ""
                for _ in range(18):
                    time.sleep(6)
                    command("screendump", filename="screen.ppm")
                    last = subprocess.check_output(["tesseract", "screen.ppm", "stdout"],
                                                   stderr=subprocess.DEVNULL, text=True)
                    if "Install Linux Mint" in " ".join(last.split()):
                        print("PASS live desktop detected from the NTFS file on one virtual disk")
                        return
                raise RuntimeError("live desktop not detected, last frame: " + last[:240])
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(5)
                except subprocess.TimeoutExpired:
                    vm.kill()
            if capture and Path("screen.ppm").exists():
                with capture.open("xb") as dest, open("screen.ppm", "rb") as src:
                    shutil.copyfileobj(src, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("--capture", type=Path, help="new PPM file for visual review")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("use a regular account with KVM access")
    iso = args.iso.absolute()
    capture = args.capture.absolute() if args.capture else None
    with tempfile.TemporaryDirectory(prefix="unsplit-live-") as work, contextlib.chdir(work):
        if shutil.disk_usage(".").free < 13 * 1024**3:
            parser.error("allow 13 GiB of temporary space")
        prepare(iso)
        boot(capture)
