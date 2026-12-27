"""Two signed kernel builds, persistent Ubuntu Desktop, disposable QEMU fixtures."""
import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ISO = "3a4c9877b483ab46d7c3fbe165a0db275e1ae3cfe56a5657e5a47c2f99a99d1e"
OVMF = Path("/usr/share/OVMF")
KERNELS = {"main": "6.8.0-31-generic", "fallback": "6.8.0-31-lowlatency"}


def run(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)


def build():
    run("openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-days", "3",
        "-keyout", "lab.key", "-out", "lab.pem", "-subj", "/CN=Unsplit disposable desktop/")
    run("virt-fw-vars", "-i", OVMF / "OVMF_VARS_4M.ms.fd", "--add-db",
        "65ad5d86-75f4-4997-9dfc-8a50b946634d", "lab.pem", "--sb", "-o", "vars.fd")
    run("sbsign", "--key", "lab.key", "--cert", "lab.pem", "--output", "boot.efi",
        "/usr/lib/systemd/boot/efi/systemd-bootx64.efi")
    run("mkfs.fat", "-F32", "-n", "DESKTOP", "-C", "efi.raw", "262144")
    run("mmd", "-i", "efi.raw", "::/EFI", "::/EFI/BOOT", "::/EFI/Unsplit",
        "::/loader", "::/loader/entries")
    run("mcopy", "-i", "efi.raw", "boot.efi", "::/EFI/BOOT/BOOTX64.EFI")
    for name, version in KERNELS.items():
        run("bash", HERE / "build.sh", "/boot/vmlinuz-" + version, "/lib/modules/" + version, name)
        entry = f"title Ubuntu Desktop ({name})\nversion {version}\nefi /EFI/Unsplit/{name}.efi\n"
        Path(name + ".conf").write_text(entry)
        run("mcopy", "-i", "efi.raw", name + ".efi", "::/EFI/Unsplit/")
        run("mcopy", "-i", "efi.raw", name + ".conf", "::/loader/entries/")
    Path("lab.key").unlink()


def disk():
    run("tar", "-cf", "modules.raw", "-C", "/",
        *["usr/lib/modules/" + k for k in KERNELS.values()])
    with Path("desktop.raw").open("xb") as out:
        out.truncate(44 * 1024**3)
    run("mkntfs", "-F", "-Q", "-s", "512", "-L", "USLAB", "desktop.raw")
    Path("seed").write_text("UNSPLIT-DESKTOP-VM")
    run("ntfscp", "desktop.raw", "seed", "/LAB.TXT")


def boot(stage, default, install=False):
    if default not in KERNELS:
        raise ValueError("bad menu entry")
    Path("loader.conf").write_text(f"default {default}.conf\ntimeout 2\neditor no\nauto-entries no\n")
    run("mcopy", "-o", "-i", "efi.raw", "loader.conf", "::/loader/")
    cmd = ["qemu-system-x86_64", "-nodefaults", "-machine", "q35,accel=kvm,smm=on",
           "-global", "driver=cfi.pflash01,property=secure,value=on", "-cpu", "host",
           "-smp", "4", "-m", "6144", "-display", "none", "-nic", "none",
           "-monitor", "none", "-serial", "file:" + stage + ".txt", "-no-reboot",
           "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.secboot.fd",
           "-drive", "if=pflash,unit=1,format=raw,file=vars.fd",
           "-device", "VGA,romfile=/usr/share/seabios/vgabios-stdvga.bin",
           "-device", "qemu-xhci", "-device", "usb-kbd", "-device", "usb-tablet",
           "-drive", "if=none,id=desk,file=desktop.raw,format=raw",
           "-device", "ide-hd,drive=desk,bus=ide.0,model=UNSPLIT-DESK-LAB",
           "-drive", "if=none,id=usb,file=efi.raw,format=raw",
           "-device", "usb-storage,drive=usb,removable=on,bootindex=1"]
    if install:
        for i, path in enumerate(("casper/minimal.squashfs", "casper/minimal.standard.squashfs",
                                  "modules.raw")):
            cmd += ["-drive", f"if=none,id=src{i},readonly=on,file={path},format=raw",
                    "-device", f"virtio-blk-pci,drive=src{i}"]
    print("Starting", stage, flush=True)
    subprocess.run(cmd, timeout=900 if install else 300, check=True)
    log = Path(stage + ".txt").read_text(errors="replace")
    return check(log, default, install, first=stage == "one")


def check(log, entry, install=False, *, first=False):
    expected = f"PASS Secure Boot entry={entry} kernel={KERNELS[entry]}"
    if (log.count("PASS Secure Boot entry=") != 1 or expected + "\n" not in log or
            "FAIL desktop" in log or "FAIL GNOME" in log):
        raise ValueError("signed kernel boot or shutdown failed")
    if install:
        if log.count("PASS Ubuntu Desktop installed") != 1 or "PASS GNOME" in log:
            raise ValueError("desktop installation failed")
        print("PASS install")
        return
    session = "same" if first else "changed"
    if (log.count("PASS scratch ") != 1 or
            f"PASS scratch 32 MiB session={session}\n" not in log):
        raise ValueError("missing persistent test sample or unexpected boot session")
    result = re.findall(r"PASS GNOME Shell \+ Calculator ext4 ([a-f0-9]{64})\n", log)
    if (len(result) != 1 or log.count("PASS desktop checked shutdown") != 1 or
            "PASS Ubuntu Desktop installed" in log or
            not log.index(expected) < log.index(result[0]) < log.index("PASS desktop checked shutdown")):
        raise ValueError("missing desktop or offline filesystem check")
    print("PASS", entry, KERNELS[entry], result[0], "session=" + session)
    return result[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=lambda s: Path(s).resolve(strict=True))
    args = parser.parse_args()
    if os.geteuid() == 0 or not os.access("/dev/kvm", os.R_OK | os.W_OK):
        parser.error("requires an ordinary account with KVM access")
    if not args.iso.is_file():
        parser.error("regular Ubuntu Desktop ISO required")
    with args.iso.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != ISO:
            parser.error("unexpected Ubuntu ISO")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="unsplit-desktop-") as temp, contextlib.chdir(temp):
        run("7z", "x", args.iso, "casper/minimal.squashfs", "casper/minimal.standard.squashfs")
        build()
        disk()
        boot("install", "main", True)
        first = boot("one", "main")
        if boot("two", "fallback") != first or boot("three", "main") != first:
            raise ValueError("persistent home data changed")
        print("PASS Ubuntu Desktop kernel switch and return")


if __name__ == "__main__":
    main()
