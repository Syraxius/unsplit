"""Run the GRUB menu and stub handoffs on disposable disks only."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from standalone_lab import fixture, OVMF

DEPS = ("qemu-system-x86_64", "grub-mkstandalone", "grub-mkfont", "grub-file",
        "grub-editenv", "grub-script-check", "mkfs.fat", "mkfs.ext4", "sfdisk",
        "mmd", "mcopy", "rsvg-convert")
RESULTS = {"windows handoff": "Windows Boot Manager", "mint handoff": "Linux Mint (Unsplit)",
           "original Mint": "Original Mint", "advanced Mint": "Advanced Mint",
           "other handoff": "External boot device"}


def launch():
    if os.geteuid() == 0 or len(sys.argv) != 1:
        raise ValueError("Start the demo without arguments as a regular user.")
    os.environ["PATH"] = "/usr/bin:/usr/sbin:/bin:/sbin"
    os.environ["LC_ALL"] = "C.UTF-8"
    missing = [tool for tool in DEPS if not shutil.which(tool)]
    vars_file, code = OVMF / "OVMF_VARS_4M.fd", OVMF / "OVMF_CODE_4M.fd"
    if missing or not code.is_file() or not vars_file.is_file():
        raise ValueError("Install the optional demo packages listed in the installer guide. "
                         "Missing tools include " + ", ".join(missing or ["OVMF 4M firmware"]) + ".")
    # This process accepts no external disk, media, firmware or loader paths.
    with tempfile.TemporaryDirectory(prefix="unsplit-demo-") as folder:
        os.chdir(folder)
        try:
            fixture(graphical=True)
            shutil.copyfile(vars_file, "vars")
            print("Starting the boot menu in QEMU. All OS entries lead to test targets.", flush=True)
            subprocess.run(["qemu-system-x86_64", "-nodefaults", "-no-user-config",
                            "-name", "Unsplit demo - simulated operating systems",
                            "-machine", "q35,accel=tcg", "-m", "768",
                            "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
                            "-drive", "if=pflash,format=raw,file=vars",
                            "-drive", "file=disk,if=none,id=nv,format=raw",
                            "-device", "nvme,serial=LAB,drive=nv,bootindex=1",
                            "-device", "qemu-xhci", "-drive", "file=other,if=none,id=stick,format=raw",
                            "-device", "usb-storage,drive=stick,bootindex=2",
                            "-device", "VGA", "-display", "gtk,gl=off", "-serial", "file:serial",
                            "-monitor", "none", "-nic", "none"], check=True, stdin=subprocess.DEVNULL)
            with open("serial", "rb") as serial:
                serial.seek(max(0, os.fstat(serial.fileno()).st_size - 4096))
                log = serial.read()
            for marker, label in RESULTS.items():
                if ("PASS " + marker).encode() in log:
                    return f"Reached the simulated {label} target."
            return "Demo closed."
        finally:
            os.chdir("/")


if __name__ == "__main__":
    try:
        os.umask(0o077)
        print(launch())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(str(exc) if isinstance(exc, ValueError) else
              "Could not run the demo. Check QEMU GTK, GRUB, fonts, free space and desktop access.",
              file=sys.stderr)
        sys.exit(1)
