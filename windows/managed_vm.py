"""Guest operations on private, uncommitted copies of the Unsplit fixture."""
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import subprocess
import time

from fixture import require
import flat
import media
from native.verify import check_ntfs
import native_lab as vm


class PowerCut(Exception):
    """Raised only after killing QEMU at a requested guest checkpoint."""


def supervisor(cut=None):
    def run(command, serial, interactive):
        # A host-side window close can also exit QEMU with status zero.
        # Only a guest-initiated shutdown can commit an interactive session.
        command += ["-qmp", "stdio"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              bufsize=0) as child:
            deadline = time.monotonic() + 900
            received = b""
            shutdown = False
            child.stdin.write(b'{"execute":"qmp_capabilities"}\n')
            try:
                while True:
                    if not interactive and time.monotonic() > deadline:
                        raise TimeoutError("guest did not shut down")
                    if cut and serial.exists() and f"CUT {cut}" in serial.read_text(errors="replace").splitlines():
                        child.kill()
                        require(child.wait() == -9, "missed requested power cut")
                        raise PowerCut(cut)
                    if not select.select([child.stdout], [], [], .04 if cut else 1)[0]:
                        continue
                    data = os.read(child.stdout.fileno(), 65536)
                    if not data:
                        break
                    received += data
                    while b"\n" in received:
                        line, received = received.split(b"\n", 1)
                        msg = json.loads(line)
                        if msg.get("event") == "SHUTDOWN":
                            shutdown = msg["data"].get("reason") == "guest-shutdown"
                require(child.wait(timeout=10) == 0 and shutdown and not cut,
                        "no clean guest shutdown")
            finally:
                if child.poll() is None:
                    child.kill()
    return run


def checked_boot(stage, usb=False, *, interactive=False, cut=None):
    guards, layout = flat.edges(vm.DISK), flat.gpt(vm.DISK)
    try:
        return vm.boot(stage, usb, interactive=interactive, supervise=supervisor(cut))
    finally:
        require(guards == flat.edges(vm.DISK), "guard or outer GPT changed")
        require(layout == flat.gpt(vm.DISK), "partition change")


def esp_write(name, data):
    Path("entry").write_bytes(data)
    media.run("mcopy", "-o", "-i", vm.ESP, "entry", f"::/{name}")


def windows(*, interactive=False, first=False):
    if not first:
        vm.select("auto-windows")
    # A fresh nonce binds the guest's Explorer and driver checks to this boot.
    token = secrets.token_hex(16).encode()
    esp_write("USBOOT.TXT", token)
    if not interactive:
        esp_write("US_AUTO.TAG", b"auto")
    checked_boot("desktop", interactive=interactive)
    require(subprocess.check_output(["mtype", "-i", vm.ESP, "::/USBOOT.OK"]) == token,
            "missing desktop acknowledgement")
    for name in ["USBOOT.TXT", "USBOOT.OK"] + ([] if interactive else ["US_AUTO.TAG"]):
        media.run("mdel", "-i", vm.ESP, f"::/{name}")
    print("PASS installed Windows desktop acknowledged this boot", flush=True)


def linux(mode, expected=None, *, cut=None):
    require(mode in ("install", "check", "shell", "cut-reserve", "cut-write", "cut-trim"),
            "invalid Linux mode")
    vm.select("unsplit.conf")
    config = ("title Unsplit Linux\nlinux /vmlinuz\ninitrd /initrd\n"
              "options console=ttyS0,115200 quiet loglevel=4 panic=-1 unsplit=")
    esp_write("loader/entries/unsplit.conf", (config + mode + "\n").encode())
    log = checked_boot("linux-" + mode, interactive=mode == "shell", cut=cut)
    print(log[log.find("view: "):] if "view: " in log else log, flush=True)
    require(f"PASS Linux {mode}" in log.splitlines() and "/dev/loop0 / ext4 rw," in log
            and log.count("Pass 5:") == 2 and "/keep: OK" in log,
            "incomplete Linux session or filesystem checks")
    found = re.findall(r"^SENTINEL ([0-9a-f]{64})$", log, re.M)
    require(len(found) == 1 and (expected is None or expected == found[0]), "sentinel mismatch")
    esp_write("loader/entries/unsplit.conf", (config + "check\n").encode())
    return found[0]


def maintenance(stick, *, remove=False):
    folder = Path("maintenance")
    folder.mkdir()
    image = folder / "usb.raw"
    shutil.copyfile(stick, image)
    if remove:
        Path("REMOVE.TAG").touch(exist_ok=False)
        media.run("mcopy", "-i", image, "REMOVE.TAG", "::/")
    report = checked_boot("maintenance", usb=True)
    require("PASS installed desktop" in report.splitlines(), "no Windows desktop evidence")
    require(("PASS detached" in report.splitlines()) == remove, "wrong maintenance operation")
    check_ntfs(report, "maintenance")


def add_linux():
    media.run("mcopy", "-i", vm.ESP, "::/EFI/Boot/bootx64.efi", "fallback.efi")
    vm.install_loader()
    return linux("install")


def restore_loader():
    # install_loader creates these paths on the lab's previously clean ESP.
    media.run("mcopy", "-o", "-i", vm.ESP, "fallback.efi", "::/EFI/Boot/bootx64.efi")
    for path in ("vmlinuz", "initrd", "loader/loader.conf", "loader/entries/unsplit.conf"):
        media.run("mdel", "-i", vm.ESP, "::/" + path)
    for path in ("loader/entries", "loader"):
        media.run("mrd", "-i", vm.ESP, "::/" + path)
    media.run("mcopy", "-i", vm.ESP, "::/EFI/Boot/bootx64.efi", "restored.efi")
    require(Path("restored.efi").read_bytes() == Path("fallback.efi").read_bytes(),
            "UEFI fallback restore failed")
