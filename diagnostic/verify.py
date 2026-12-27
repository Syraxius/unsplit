"""Boot the actual removable image against only disposable devices under OVMF."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

OVMF = Path("/usr/share/OVMF")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def disk_stats(devices, expected, storage=False, usb_write=False):
    reads = {}
    for device in devices:
        name = device.get("device")
        if name in expected:
            stats = device["stats"]
            for counter in ("wr_bytes", "wr_operations"):
                if usb_write and name == "stick":
                    require(stats[counter] > 0, f"missing USB {counter}")
                else:
                    require(stats[counter] == 0, f"unexpected {name} {counter}")
            for counter in ("unmap_operations", "unmap_bytes", "failed_wr_operations", "invalid_wr_operations"):
                require(stats[counter] == 0, f"unexpected {name} {counter}")
            reads[name] = stats["rd_bytes"]
    require(set(reads) == expected and reads.get("stick", 0) > 0, "missing drive read evidence")
    if storage:
        require(reads.get("ssd", 0) == 0, "unexpected SSD reads")
    else:
        require(all(reads.values()), "missing inventory read evidence")
    return reads


def check_output(lines, partitions, storage=False):
    required = ["Read-only system interfaces", "UEFI startup", "Expected kernel",
                "Target model or lab VM"]
    if storage:
        required += ["Only RAM and loop devices visible", "NTFS3 kernel driver",
                     "Sparse image in scratch NTFS", "ext4 initialized", "32 MiB written",
                     "Every byte verified after remount", "Delete and TRIM",
                     "Read-only remount and markers", "Allocation and space return"]
        receipts = [s for s in lines if s.startswith("  NTFS free KiB")]
        require(len(receipts) == 1, "expected one NTFS capacity measurement")
        verify_capacity(receipts[0])
        result = "PASS"
    else:
        required += ["VMD, NVMe and filesystem modules", "NTFS3 registered",
                     "ext4 registered", "Loop driver present"]
        counts = f"  NVMe namespaces {int(partitions > 0)}     Partitions {partitions}"
        require(lines.count(counts) == 1, "unexpected disk inventory")
        result = "PASS" if partitions == 7 else "CHECK"
    for name in required:
        require(lines.count("  OK     " + name) == 1, "missing check " + name)
    require([s for s in lines if s.startswith("  RESULT ")] == ["  RESULT " + result],
            "unexpected boot result")
    require(lines.count("  Powering off") == 1, "no power-off receipt")
    return result


def verify_capacity(receipt):
    match = re.fullmatch(r"  NTFS free KiB    (\d+) -> (\d+) -> (\d+)", receipt)
    require(match, "invalid capacity measurement")
    before, after, final = map(int, match.groups())
    require(max(before, final) <= 256 * 1024 and before - after >= 32 * 1024 and
            final - after >= 31 * 1024, "NTFS space change outside expected range")


def observe(vm, folder, devices, storage=False, usb_write=False, *, desktop_phase=None, key=None):
    end = time.monotonic() + (210 if desktop_phase else 150)
    controls = folder / "monitor"
    while not controls.exists():
        require(vm.poll() is None and time.monotonic() < end, "no VM monitor")
        time.sleep(.1)
    events = []
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(10)
        client.connect(str(controls))
        with client.makefile("rwb") as io:
            require("QMP" in json.loads(io.readline()), "no QMP greeting")

            def query(command, **kwargs):
                io.write(json.dumps(dict(execute=command, arguments=kwargs)).encode() + b"\n")
                io.flush()
                while True:
                    data = json.loads(io.readline())
                    if "event" in data:
                        events.append(data)
                        continue
                    require("return" in data, f"QMP failed on {command}")
                    return data["return"]

            query("qmp_capabilities")
            screenshot = False
            shown = None
            ready = None
            picker = desktop = False
            log = folder / "boot.txt"
            while query("query-status")["status"] != "shutdown":
                require(vm.poll() is None and time.monotonic() < end, "shutdown timeout")
                output = log.read_bytes() if not screenshot and log.exists() else b""
                if desktop_phase and b"  X server ready" in output:
                    if ready is None:
                        ready = time.monotonic()
                    elapsed = time.monotonic() - ready
                    if desktop_phase == "A" and not picker and elapsed >= 6:
                        query("screendump", filename="picker.png", format="png")
                        picker = True
                        if key:
                            query("send-key", keys=[{"type": "qcode", "data": key}])
                    if not desktop and elapsed >= (40 if desktop_phase == "A" and not key else 14):
                        query("screendump", filename="desktop.png", format="png")
                        desktop = True
                if b"Automatic power-off" in output:
                    require(not desktop_phase or desktop, "desktop session ended early")
                    shown = time.monotonic()
                    query("screendump", filename="display.png", format="png")
                    screenshot = True
                time.sleep(.25)
            require(any(e["event"] == "SHUTDOWN" and e["data"].get("reason") == "guest-shutdown"
                        for e in events), "expected guest power-off")
            require(shown and time.monotonic() - shown >= 55, "screen visible too briefly")
            reads = disk_stats(query("query-blockstats"), devices, storage, usb_write)
            query("quit")
            return reads, log.read_text(errors="replace").splitlines()


def boot_command():
    return ["qemu-system-x86_64", "-nodefaults", "-no-reboot", "-no-shutdown",
            "-machine", "q35,accel=kvm", "-cpu", "host", "-smp", "2", "-m", "2048",
            "-display", "none", "-monitor", "none", "-nic", "none", "-serial", "file:boot.txt",
            "-qmp", "unix:monitor,server=on,wait=off",
            "-drive", f"if=pflash,format=raw,unit=0,file={OVMF}/OVMF_CODE_4M.fd,readonly=on",
            "-drive", "if=pflash,format=raw,unit=1,file=vars.fd",
            "-device", "VGA,romfile=/usr/share/seabios/vgabios-stdvga.bin", "-device", "qemu-xhci",
            "-drive", "if=none,id=stick,file=usb.raw,format=raw",
            "-device", "usb-storage,drive=stick,removable=on,bootindex=1"]


def test(image, partitions, capture=None, storage=False):
    require(partitions in (7, 6, 0), "unknown test fixture")
    with tempfile.TemporaryDirectory(prefix="unsplit-uefi-") as temp:
        folder = Path(temp)

        def run(*args, text=None):
            subprocess.run(args, cwd=folder, input=text, text=True, stdout=subprocess.DEVNULL, check=True)

        run("mkfs.fat", "-F32", "-n", "USPTEST", "-C", "usb.raw", "131072")
        run("mmd", "-i", "usb.raw", "::/EFI", "::/EFI/BOOT")
        run("mcopy", "-i", "usb.raw", image, "::/EFI/BOOT/BOOTX64.EFI")
        shutil.copyfile(OVMF / "OVMF_VARS_4M.fd", folder / "vars.fd")
        args = boot_command()
        targets = {"stick": folder / "usb.raw"}
        if partitions:
            targets["ssd"] = disk = folder / "disk.raw"
            with disk.open("xb") as out:
                out.truncate(512 * 1024**2)
            run("sfdisk", "--no-reread", "--no-tell-kernel", disk,
                text="label: gpt\n" + "size=48M\n" * partitions)
            args += ["-drive", "if=none,id=ssd,file=disk.raw,format=raw",
                     "-device", "nvme,drive=ssd,serial=LAB-DISK"]
        before = {name: digest(path) for name, path in targets.items()}
        with subprocess.Popen(args, cwd=folder) as vm:
            try:
                reads, lines = observe(vm, folder, set(targets), storage)
                require(vm.wait(timeout=8) == 0, "VM failed")
            finally:
                if vm.poll() is None:
                    vm.kill()
        result = check_output(lines, partitions, storage)
        require(before == {name: digest(path) for name, path in targets.items()}, "disk bytes changed")
        if storage:
            print(next(s for s in lines if s.startswith("  NTFS free KiB")), flush=True)
        if capture:
            with capture.open("xb") as out:
                out.write((folder / "display.png").read_bytes())
        print(f"PASS partitions={partitions} result={result} read_bytes={reads} "
              "writes=0 discards=0 identical_disks guest_poweroff", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--storage", action="store_true", help="verify RAM-only storage test 02")
    parser.add_argument("--capture", type=Path, help="new file for the 7-partition screen")
    parser.add_argument("--partitions", type=int, choices=(7, 6, 0), nargs="+", default=[7, 6, 0])
    args = parser.parse_args()
    require(os.geteuid() != 0 and os.access("/dev/kvm", os.R_OK | os.W_OK),
            "use an ordinary account with KVM access")
    os.umask(0o077)
    image = args.image.resolve(strict=True)
    require(image.is_file() and image.name == "BOOTX64.EFI", "expected the local diagnostic image")
    print("Image SHA-256", digest(image), flush=True)
    for count in args.partitions:
        test(image, count, args.capture if count == 7 else None, args.storage)
