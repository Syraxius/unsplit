"""Boot checks 03 through 06 on private USB images and reject unpaired media."""
import argparse
import hashlib
import mmap
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import verify
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import verify

require = verify.require
DRIVE = "usb.raw@@1048576"


def check_ext4(folder, image="root.ext4"):
    # e2fsck can report future mount/write times and still exit successfully.
    check = subprocess.run(["e2fsck", "-fn", image], cwd=folder,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, env={**os.environ, "LC_ALL": "C"},
                           text=True, errors="replace")
    require(check.returncode == 0, "offline ext4 check failed\n" + check.stdout)
    require("in the future" not in check.stdout.lower(),
            "ext4 clock warning after USB boot\n" + check.stdout)


def result(lines, phase):
    expected = "CHECK" if phase == "mismatch" else "PASS"
    require([s for s in lines if s.startswith("  RESULT ")] == ["  RESULT " + expected],
            "unexpected USB result")
    require(lines.count("  Powering off") == 1, "missing shutdown")
    require("  OK     Single removable USB partition" in lines, "no removable media evidence")
    if phase == "mismatch":
        require("  CHECK  Paired scratch image, read-only" in lines, "expected pairing refusal")
        return
    require("  OK     USB persistence stage" in lines and
            "  OK     Paired scratch image, read-only" in lines, "missing pairing evidence")
    if phase == "C":
        require("  COMPLETE     Read-only recheck. No new trial." in lines, "unexpected extra write")
        return
    require("  OK     Final read-only verification" in lines, "missing final verification")
    if phase == "B":
        require("  OK     Previous boot: every byte verified" in lines, "missing cross-boot verification")
    rows = [s for s in lines if s.startswith("  USB image NTFS free KiB")]
    require(len(rows) == 1, "expected one USB space measurement")
    parsed = re.fullmatch(r"  USB image NTFS free KiB    (\d+) -> (\d+)", rows[0])
    require(parsed, "bad free space measurement")
    start, end = map(int, parsed.groups())
    require(max(start, end) <= 256*1024 and
            (start-end if phase == "A" else end-start) == 32768, "expected exact 32 MiB change")
    return start, end


REFUSALS = {"mismatch": "Paired USB and boot stage", "tamper": "{system} image and home state",
            "clock": "Temporary UTC adjustment", "early": "Temporary UTC adjustment",
            "sample": "{system} image and home state", "full": "{system} image and home state",
            "replay": "Paired USB and boot stage"}


SKIES = {"1": ("Lagoon", 0x072442), "2": ("Ember", 0x391c52), "3": ("Iris", 0x18154c)}


def alpine_result(lines, phase):
    return system_result(lines, phase)


def system_result(lines, phase, *, desktop=False, key=None):
    system = "Ubuntu" if desktop else "Alpine"
    require((phase in ("A", "B") or phase in REFUSALS) and (phase != "sample" or desktop),
            "unknown system stage")
    require(key is None or (desktop and key in SKIES), "unknown wallpaper")
    refused = phase in REFUSALS
    expected = "CHECK" if refused else "PASS"
    require([s for s in lines if s.startswith("  RESULT ")] == ["  RESULT " + expected]
            and lines.count("  Powering off") == 1, "unexpected boot or shutdown")
    require(lines.count("  OK     Single removable USB partition") == 1, "USB not found")
    stages = [s for s in lines if re.match(r"  [12] / 2 ", s)]
    if refused:
        reason = REFUSALS[phase].format(system=system)
        require(not stages and "  X server ready" not in lines and "  CHECK  " + reason in lines,
                "missing refusal before root switch")
        return None
    require(stages == ["  1 / 2     BOOT AND SAVE" if phase == "A" else
                       "  2 / 2     READ-ONLY BOOT"], "wrong system stage")
    require(not any(s.startswith("  CHECK  ") for s in lines), "unexpected failed check")
    if desktop:
        sky = SKIES[key or "1"][0]
        method = "disk" if phase == "B" else "keyboard" if key else "timer"
        require(lines.count("  X server ready") == 1 and
                [s for s in lines if s.startswith("  Wallpaper")] == [f"  Wallpaper         {sky} / {method}"],
                "unexpected desktop or wallpaper")
    tests = ["Paired USB and boot stage", system + " image and home state", "Temporary UTC adjustment",
             "Xorg, IceWM, D-Bus and user desktop" if desktop else "Alpine 3.22.8 PID 1, shell, apk and syslog",
             "Home and " + system + " root unmounted",
             "NTFS and USB unmounted", "Nested Linux boot"]
    if phase == "A":
        tests.extend(["Prepared writable home", "Saved and checked 32 MiB in /home",
                      "Next boot is read-only"])
    else:
        tests.append("Previous boot: all 32 MiB verified")
    for test in tests:
        require(lines.count("  OK     " + test) == 1, "missing receipt for " + test)
    rows = [s for s in lines if s.startswith("  Sample SHA-256")]
    require(len(rows) == 1 and re.fullmatch(r"  Sample SHA-256    [0-9a-f]{16}\.\.\.", rows[0]),
            "missing sample checksum")
    return rows[0].split()[-1][:-3]


def home_file(folder, name):
    return subprocess.check_output(["debugfs", "-R", "cat /" + name, "root.ext4"],
                                   cwd=folder, stdin=subprocess.DEVNULL)


def damage_sample(folder):
    # Work on the temporary VM disk between boots. Locate a unique, aligned
    # page of pixel data far from the palette tag and leave metadata intact.
    pixels = bytearray(home_file(folder, "sample"))
    with (folder / "usb.raw").open("r+b") as disk, mmap.mmap(disk.fileno(), 0) as image:
        for offset in range(4 * 1024**2, 8 * 1024**2, 4096):
            page = pixels[offset:offset + 4096]
            pos = image.find(page)
            if pos >= 0 and image.find(page, pos + 1) < 0:
                pixels[offset] ^= 1
                image[pos] ^= 1
                image.flush()
                return hashlib.sha256(pixels).hexdigest()
    raise ValueError("could not isolate a wallpaper page")


def offline_sample(folder, prefix, sky=None):
    data = home_file(folder, "sample")
    digest = hashlib.sha256(data).hexdigest()
    require(len(data) == 32 * 1024**2 and digest.encode() == home_file(folder, "sample.sha") and
            digest.startswith(prefix), "offline sample mismatch")
    if sky is not None:
        require(int.from_bytes(data[:4], "little") == SKIES[sky][1], "wrong wallpaper on disk")
    return digest


def shared_result(lines, key, keyboard):
    """Independently check every balance and admission decision in KiB."""
    counts = {"at": (1, 0), "usb": (0, 1), "both": (1, 1), "none": (0, 0)}
    require(keyboard in counts and (key is None or (key in SKIES and keyboard != "none")),
            "invalid input fixture")
    at, usb = counts[keyboard]
    choice, method = (int(key), "keyboard") if key else (1, "timer")
    inner = 48 + 16*choice
    native = 192 - inner
    require([s for s in lines if s.startswith("  Inputs ")] ==
            [f"  Inputs AT {at} USB {usb}   Option {choice} / {method}"], "input mismatch")
    require([s for s in lines if s.startswith("  Direct NTFS")] ==
            [f"  Direct NTFS {native} MiB   Linux {inner} MiB   Reserve 40 MiB"], "wrong load")
    expected = ["Single removable USB partition", "USB keyboard drivers", "Paired USB and boot stage",
                "Ubuntu image and home state", "Temporary UTC adjustment", "Prepared writable home",
                "Xorg, IceWM, D-Bus and user desktop", "24 MiB blocked by NTFS reserve",
                "24 MiB retry allowed and data verified", "Shared allocation, TRIM and markers",
                "Home and Ubuntu root unmounted", "Single boot complete", "NTFS and USB unmounted",
                "Nested Linux boot"]
    require([s for s in lines if s.startswith("  RESULT ")] == ["  RESULT PASS"] and
            not any(s.startswith("  CHECK  ") for s in lines) and
            lines.count("  X server ready") == lines.count("  Powering off") == 1 and
            all(lines.count("  OK     " + test) == 1 for test in expected), "incomplete shared space boot")
    labels = ["Start", "Direct write", "Linux write", "Direct delete", "Linux retry", "Linux TRIM"]
    rows = [s for s in lines if any(s.startswith("  " + label + " ") for label in labels)]
    require(len(rows) == len(labels), "missing space readings")
    balances = []
    for label, row in zip(labels, rows):
        values = re.fullmatch(r"  " + label + r" +(\d+) +(\d+)", row)
        require(values, "invalid space reading")
        outer, home = map(int, values.groups())
        require(40*1024 <= outer <= 512*1024 and 0 <= home <= 160*1024, "invalid balance")
        balances.append((outer, home))
    # Expected decreases in free space at each transition, in MiB.
    changes = [(native, 0), (inner, inner), (-native, 0), (24, 24), (-inner-24, -inner-24)]
    for before, after, changeset in zip(balances, balances[1:], changes):
        for start, end, delta in zip(before, after, changeset):
            require(abs(start-end-delta*1024) <= (1024 if delta else 0), "allocation mismatch")
    require(balances[2][0] < 64*1024 <= balances[3][0] and balances[2][1] >= 24*1024,
            "expected refusal on host reserve alone, then successful retry")
    require(all(abs(a-b) <= 1024 for a, b in zip(balances[0], balances[-1])), "space leak")
    return balances


def trial(source, mismatch, capture=None, *, alpine=False, fault=None, desktop=False, key=None,
          share=False, keyboard="at"):
    require(not (desktop and share), "select one desktop test")
    require(keyboard == "at" or (share and keyboard in ("usb", "both", "none")),
            "keyboard fixture requires shared space test")
    require(keyboard != "none" or not key, "no keyboard attached")
    desktop = desktop or share
    system = alpine or desktop
    require(not (alpine and desktop), "select one system")
    require(key is None or (desktop and key in SKIES and not mismatch and not fault),
            "send keys only to a normal desktop test")
    root = "desktop.ext4" if desktop else "alpine.ext4"
    require(os.geteuid() != 0 and os.access("/dev/kvm", os.R_OK | os.W_OK), "ordinary KVM account required")
    known_fault = fault in ("clock", "early", "tamper") or (desktop and not share and fault == "sample")
    known_fault |= share and fault in ("replay", "full")
    require(fault is None or (system and not mismatch and known_fault),
            "use one fault with a system test")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="unsplit-persist-") as temp:
        folder = Path(temp)

        def run(*args, text=None, out=subprocess.DEVNULL):
            subprocess.run(args, cwd=folder, input=text, text=True, stdout=out, check=True)

        usb, ssd = folder / "usb.raw", folder / "disk.raw"
        with usb.open("xb") as out:
            out.truncate((641 if desktop else 513) * 1024**2)
        run("sfdisk", "--no-reread", "--no-tell-kernel", usb, text="label: dos\nstart=2048, type=c\n")
        run("mkfs.fat", "--offset=2048", "-F32", usb)
        subdir = "UNSPLIT6" if share else "UNSPLIT5" if desktop else "UNSPLIT4" if alpine else "UNSPLIT3"
        paths = ["EFI/BOOT/BOOTX64.EFI", subdir + "/PAIR.ID", subdir + "/POOL.IMG"]
        if share and (source / "CHECK07.cmd").is_file():
            paths.append("CHECK07.cmd")
        run("mmd", "-i", DRIVE, "::/EFI", "::/EFI/BOOT", "::/" + subdir)
        for name in paths:
            file = source / name
            require(file.is_file() and file.resolve() == file, "expected local build files")
            if mismatch and name.endswith("PAIR.ID"):
                file = folder / "wrong"
                file.write_bytes(bytes(b ^ 1 for b in (source / name).read_bytes()))
            if system and name.endswith(".IMG"):
                with (folder / "base").open("xb") as out:
                    run("ntfscat", file, "/" + root, out=out)
                if fault == "full":
                    shutil.copyfile(file, folder / "full")
                    file = folder / "full"
                    (folder / "pad").write_bytes(b"p" * (16 * 1024**2))
                    run("ntfscp", file, "pad", "/pad")
                if fault == "tamper":
                    # Damage an unused byte of a disposable copy, leaving ext4 intact.
                    shutil.copyfile(file, folder / "tampered")
                    file = folder / "tampered"
                    with (folder / "base").open("r+b") as out:
                        first = out.read(1)[0]
                        out.seek(0)
                        out.write(bytes([first ^ 1]))
                    run("ntfscp", file, "base", "/" + root)
            run("mcopy", "-i", DRIVE, file, "::/" + name)
        with ssd.open("xb") as out:
            out.truncate(512 * 1024**2)
        run("sfdisk", "--no-reread", "--no-tell-kernel", ssd, text="label: gpt\n" + "size=48M\n"*7)
        initial = verify.digest(ssd)
        command = verify.boot_command() + ["-drive", "if=none,id=ssd,file=disk.raw,format=raw",
                                           "-device", "nvme,drive=ssd,serial=LAB-DISK"]
        if keyboard in ("usb", "none"):
            command[command.index("-machine") + 1] += ",i8042=off"
        if keyboard in ("usb", "both"):
            command += ["-device", "usb-kbd"]
        previous = None
        phases = ["A"] if share else ["A", "B"] if system else ["A", "B", "C"]
        if fault == "sample":
            phases = ["A", "sample"]
        elif fault == "replay":
            phases = ["A", "replay"]
        elif mismatch or fault:
            phases = ["mismatch" if mismatch else fault]
        for phase in phases:
            writes = phase == "A" or (not system and phase == "B")
            shutil.copyfile(verify.OVMF / "OVMF_VARS_4M.fd", folder / "vars.fd")
            for name in ("monitor", "boot.txt", "display.png", "desktop.png", "picker.png"):
                (folder / name).unlink(missing_ok=True)
            if phase == "sample":
                damaged = damage_sample(folder)
            before = verify.digest(usb)
            clock = []
            if system:
                # Use unambiguous years in both directions. A requested 1970
                # was interpreted as 2070 in this QEMU/OVMF configuration.
                base = {"clock": "2070-01-01T00:00:00", "early": "2020-01-01T00:00:00"}.get(
                    fault, time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + 8*3600)))
                clock = ["-rtc", "base=" + base]
            with subprocess.Popen(command + clock, cwd=folder, stdin=subprocess.DEVNULL) as vm:
                try:
                    screen = phase if desktop and phase in ("A", "B") else None
                    reads, lines = verify.observe(vm, folder, {"stick", "ssd"}, True, writes,
                                                  desktop_phase=screen, key=key)
                    require(vm.wait(timeout=8) == 0, "VM failed")
                finally:
                    if vm.poll() is None:
                        vm.kill()
            require(verify.digest(ssd) == initial, "SSD changed")
            require((verify.digest(usb) != before) == writes, "unexpected USB state")
            measure = (shared_result(lines, key, keyboard) if share and phase == "A"
                       else system_result(lines, phase, desktop=desktop, key=key) if system
                       else result(lines, phase))
            if capture is not None:
                images = {"display.png": f"{phase}.png"}
                if screen:
                    images["desktop.png"] = f"{phase}-desktop.png"
                    if phase == "A":
                        images["picker.png"] = "picker.png"
                for src, dest in images.items():
                    with (capture / dest).open("xb") as out:
                        out.write((folder / src).read_bytes())
            for name in paths:
                run("mcopy", "-o", "-i", DRIVE, "::/" + name, "copy")
                if name.endswith(".IMG"):
                    run("ntfs-3g.probe", "--readonly", "copy")
                    with (folder / "root.ext4").open("wb") as out:
                        run("ntfscat", "copy", "/root.ext4", out=out)
                    check_ext4(folder)
                    if system:
                        with (folder / root).open("wb") as out:
                            run("ntfscat", "copy", "/" + root, out=out)
                        check_ext4(folder, root)
                        require(verify.digest(folder / root) == verify.digest(folder / "base"),
                                "system root changed")
                        if share:
                            with (folder / "state").open("wb") as out:
                                run("ntfscat", "copy", "/USBTEST", out=out)
                            marker = b"C" if phase in ("A", "replay") else b"A"
                            require((folder / "state").read_bytes() ==
                                    (source / subdir / "PAIR.ID").read_bytes() + marker, "wrong USB stage")
                        elif phase in ("A", "B"):
                            measure = offline_sample(folder, measure, (key or "1") if desktop else None)
                        if phase == "sample":
                            require(hashlib.sha256(home_file(folder, "sample")).hexdigest() == damaged and
                                    damaged != previous and home_file(folder, "sample.sha") == previous.encode(),
                                    "expected one-bit corruption of saved wallpaper only")
                elif not (mismatch and name.endswith("PAIR.ID")):
                    require(verify.digest(folder / "copy") == verify.digest(source / name), "media changed")
            if phase == "B":
                require(measure == (previous if system else previous[::-1]), "cross-boot mismatch")
            previous = measure
            metric = "free_KiB" if share else "sample_sha256" if system else "free_KiB"
            print(f"PASS stage={phase} {metric}={measure} reads={reads} usb_write={writes} "
                  "ssd_unchanged ext4_ok guest_poweroff", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--mismatch", action="store_true", help="test refusal with the wrong pairing tag")
    parser.add_argument("--alpine", action="store_true", help="test the two nested Linux boots of check 04")
    parser.add_argument("--desktop", action="store_true", help="test the two graphical boots of check 05")
    parser.add_argument("--share", action="store_true", help="test the shared space check 06")
    parser.add_argument("--keyboard", choices=("usb", "at", "both", "none"), default="at")
    parser.add_argument("--key", choices=SKIES, help="select option with a number key, default lets timer expire")
    parser.add_argument("--fault", choices=("clock", "early", "tamper", "sample", "replay", "full"), help="negative system test")
    parser.add_argument("--capture", type=Path, help="existing directory for new screenshots")
    args = parser.parse_args()
    trial(args.source.resolve(strict=True), args.mismatch, args.capture, alpine=args.alpine,
          fault=args.fault, desktop=args.desktop, key=args.key, share=args.share, keyboard=args.keyboard)
