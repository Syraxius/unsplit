"""Exercise trial 09 using the trial 08 copy and synthetic files only."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

import trial_lab as lab
from internal import grub_hook, grub_menu
from trial_lab import KIT, SYSTEM, OVMF, MIB, run, sized, build, disk_hash

MINT_GRUB = Path("mint-grub").resolve()
INITIAL = lab.Clock("Asia/Singapore", hardware=480, local=480)
CHANGED = lab.Clock("Asia/Jakarta", hardware=480, local=420)

CHECK = r"""
if $b grep -q 'Unsplit 09' /run/unsplit-trial; then
    echo "OBSERVED UTC $($b date +%s)" >/dev/console
    trap 'echo "FAIL 09 - session line $LINENO"; $b poweroff -f' EXIT
    $b grep -q '^/dev/loop0 / ext4 rw,' /proc/mounts
    $b grep -q '^/dev/nvme0n1p3 /run/initramfs/outer ntfs3 rw,' /proc/mounts
    $b grep -q '^/dev/loop0 / ext4 ' /etc/fstab
    [ "$($b cat /sys/class/block/nvme0n1p5/ro)" = 1 ]
    [ "$($b cat /sys/class/block/nvme0n1p1/ro)" = 1 ]
    [ -x /run/initramfs/shutdown ]
    [ -s /run/unsplit-check/evidence.json ]
    [ -e /run/systemd/system/timers.target.wants/unsplit-check.timer ]
    if [ -x /usr/bin/python3 ]; then
        /usr/bin/systemctl is-active unsplit-check.timer
        for i in $($b seq 1 30); do
            [ ! -e /run/unsplit-check/report.json ] || break
            $b sleep 1
        done
        if [ ! -s /run/unsplit-check/after.json ]; then
            /usr/bin/systemctl status --no-pager unsplit-check.service || :
            /usr/bin/journalctl -u unsplit-check.service --no-pager | $b tail -25 || :
            exit 1
        fi
        /usr/bin/python3 -ISB -c '
import sys
sys.path.insert(0, "/run/unsplit-check/check.pyz")
from manager.equivalence import RUNTIME, status
from manager.plan import load
r = status()
after = load(RUNTIME / "after.json")
assert not after["clock_jump"]
assert all(r["checks"][k] == "same" for k in ("metadata", "contents", "links", "running_kernel"))
assert r["checks"]["handoff"] == "expected" and not r["reclaim_authorized"]
assert r["verdict"] == "REVIEW REQUIRED"  # the offline lab has no NTP
'
        echo "PASS 09 - scheduled verification"
    fi
    $b su -s /bin/sh demo -c '/usr/bin/dbus-send --system --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames'
    cd /home/demo
    if [ -e proof ]; then
        $b sha256sum -c proof
        [ "$($b readlink /etc/localtime)" = /usr/share/zoneinfo/Asia/Jakarta ]
        echo 'PASS 09 - previous user data verified'
        action=poweroff
    else
        $b su -s /bin/sh demo -c 'cd /home/demo && /bin/busybox dd if=/dev/urandom of=sample bs=1M count=4 && /bin/busybox sha256sum sample >proof'
        # Change only the synthetic migrated installation. Leave the RTC and loader alone.
        $b ln -sf /usr/share/zoneinfo/Asia/Jakarta /etc/localtime
        echo 'PASS 09 - first user write'
        action=reboot
    fi
    /usr/bin/systemctl --no-block "$action"
    trap - EXIT
    exit 0
fi
"""


def part_offset(n):
    table = json.loads(run("sfdisk", "-J", "disk"))["partitiontable"]
    return table["partitions"][n-1]["start"] * 512


def install(name, n):
    with open("disk", "r+b") as dst, open(name, "rb") as src:
        dst.seek(part_offset(n))
        shutil.copyfileobj(src, dst)


def get_windows(name):
    with open("disk", "rb") as src, open(name, "wb") as dst:
        src.seek(lab.offset)
        for _ in range(512):
            dst.write(src.read(MIB))


def extract(host, path, name):
    with open(name, "wb") as dst:
        subprocess.run(["ntfscat", host, path], stdout=dst, check=True)


def provision():
    token, lab.offset = lab.fixture(CHECK, INITIAL)
    lab.reset_windows()
    lab.arm(token)
    lab.boot("verified 08 seed", "PASS 08 - copied root running", True, INITIAL)
    get_windows("seed")
    extract("seed", f"/Unsplit-{token}/mint.ext4", "ext")
    uuid = run("blkid", "-p", "-s", "UUID", "-o", "value", "ext")
    target = json.loads(Path("target.json").read_text())
    build(KIT, Path("internal").resolve(), target, lab=True, existing_token=token,
          persistent_uuid_hash=hashlib.sha256((uuid + "\n").encode()).hexdigest())
    fsid = run("blkid", "-p", "-s", "UUID", "-o", "value", "mint")
    sized("efi", 70)
    run("mkfs.vfat", "-F32", "efi")
    esp = run("blkid", "-p", "-s", "UUID", "-o", "value", "efi")
    Path("custom.cfg").write_text(grub_hook())
    Path("unsplit-menu.cfg").write_text(grub_menu(fsid, esp))
    run("debugfs", "-w", "-R", "mkdir /boot/grub", "mint")
    for cfg in ("custom.cfg", "unsplit-menu.cfg"):
        run("grub-script-check", cfg)
        run("debugfs", "-w", "-R", f"write {cfg} /boot/grub/{cfg}", "mint")
    run("debugfs", "-w", "-R", "write internal/BOOTX64.EFI /boot/unsplit-09.efi", "mint")
    Path("grub.cfg").write_text(f"""serial --speed=115200
terminal_output serial
search --no-floppy --fs-uuid --set=bootdev {fsid}
set prefix=($bootdev)/boot/grub
set timeout_style=menu
set timeout=-1
set default=0
menuentry 'Original Mint' {{
    echo 'PASS stock Mint route'
    reboot
}}
menuentry 'Advanced options' {{
    echo 'PASS original advanced menu'
    reboot
}}
source $prefix/custom.cfg
""")
    run("debugfs", "-w", "-R", "write grub.cfg /boot/grub/grub.cfg", "mint")
    run("mmd", "-i", "efi", "::/EFI", "::/EFI/BOOT")
    # A distinct harmless EFI application stands in for Windows Boot Manager.
    Path("windows.cfg").write_text("serial --speed=115200\nterminal_output serial\n"
                                   "echo 'PASS Windows EFI route'\nreboot\n")
    run("grub-mkstandalone", "-O", "x86_64-efi", "--locales=", "--fonts=",
        "--modules=serial reboot", "-o", "windows.efi", "boot/grub/grub.cfg=windows.cfg")
    run("mmd", "-i", "efi", "::/EFI/Microsoft", "::/EFI/Microsoft/Boot")
    run("mcopy", "-i", "efi", "windows.efi", "::/EFI/Microsoft/Boot/bootmgfw.efi")
    if MINT_GRUB.is_dir():
        print("Testing Mint shim and GRUB", flush=True)
        Path("grub.cfg").write_text(f"search.fs_uuid {fsid} root\n"
                                    "set prefix=($root)'/boot/grub'\nconfigfile $prefix/grub.cfg\n")
        run("mmd", "-i", "efi", "::/EFI/ubuntu")
        run("mcopy", "-i", "efi", MINT_GRUB / "shimx64.efi", "::/EFI/BOOT/BOOTX64.EFI")
        run("mcopy", "-i", "efi", MINT_GRUB / "grubx64.efi", "::/EFI/BOOT/grubx64.efi")
        for dest in ("BOOT", "ubuntu"):
            run("mcopy", "-i", "efi", "grub.cfg", f"::/EFI/{dest}/grub.cfg")
    else:
        run("grub-mkstandalone", "-O", "x86_64-efi", "--locales=", "--fonts=",
            "--modules=part_gpt ext2 fat normal search search_fs_uuid chain serial configfile test echo reboot",
            "-o", "grub.efi", "boot/grub/grub.cfg=grub.cfg")
        run("mcopy", "-i", "efi", "grub.efi", "::/EFI/BOOT/BOOTX64.EFI")
    run("e2fsck", "-fn", "mint")
    install("mint", 5)
    install("efi", 1)
    return token


def boot(expected, writing=False, choice=1, clock=INITIAL):
    before = disk_hash(lab.offset if writing else None)
    shutil.copy(OVMF / "OVMF_VARS_4M.fd", "vars")
    start, tick = clock.now(), time.monotonic()
    cmd = ["qemu-system-x86_64", "-machine", "q35,accel=kvm", "-cpu", "host", "-rtc", clock.rtc(start),
           "-m", "2048", "-smp", "2", "-smbios", "type=1,product=UnsplitLab08",
           "-drive", f"if=pflash,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.fd",
           "-drive", "if=pflash,format=raw,file=vars",
           "-drive", "file=disk,if=none,id=nv,format=raw",
           "-device", "nvme,serial=LAB,drive=nv,bootindex=1", "-display", "none",
           "-serial", "file:serial", "-monitor", "unix:monitor,server,nowait", "-no-reboot", "-nic", "none"]
    serial = Path("serial")
    serial.write_bytes(b"")
    with subprocess.Popen(cmd) as guest:
        try:
            def wait_for(label):
                for _ in range(150):
                    if label in serial.read_bytes():
                        return
                    if guest.poll() is not None:
                        break
                    time.sleep(.1)
                raise RuntimeError("missing menu " + repr(label))

            def choose(index):
                time.sleep(.3)
                for key in ["down"] * index + ["ret"]:
                    control.sendall(f"sendkey {key}\n".encode())
                    time.sleep(.2)

            wait_for(b"Linux (GRUB)")
            screen = serial.read_bytes()
            if b"Windows" not in screen or b"Advanced options" in screen:
                raise RuntimeError("unexpected initial menu")
            with socket.socket(socket.AF_UNIX) as control:
                control.connect("monitor")
                choose(choice)
                if choice == 2:
                    wait_for(b"Advanced options")
                    choose(1)
            guest.wait(timeout=55)
        except BaseException:
            guest.kill()
            print(serial.read_bytes()[-1400:].decode(errors="replace"))
            raise
    log = serial.read_text(errors="replace")
    if "Correct links count" in log:
        raise RuntimeError("Unexpected NTFS3 link-count correction during persistent trial")
    if (guest.returncode or expected not in log or ("STOP 09" in log) != (not writing and choice == 1)
            or ("PASS 09 - clean ext4, loop detached, NTFS closed" in log) != writing):
        raise RuntimeError(log[-1900:])
    if writing:
        clock.check(log, start, time.monotonic() - tick)
        if (SYSTEM / "usr/bin/python3").exists() and "PASS 09 - scheduled verification" not in log:
            raise RuntimeError("missing scheduled verification")
    if disk_hash(lab.offset if writing else None) != before:
        raise RuntimeError("unexpected disk modification")
    print("OK", expected, flush=True)


def check_clean(token):
    get_windows("closed")
    assert "Volume Flags: 0x0000" in " ".join(run("ntfsinfo", "-m", "closed").split())
    entry = "/Unsplit-" + token
    assert "active09" not in run("ntfsls", "-p", entry, "closed")
    extract("closed", entry + "/mint.ext4", "ext")
    run("e2fsck", "-fn", "ext")
    assert "nvme0n1p5" in run("debugfs", "-R", "cat /etc/fstab", "ext")
    print("OK clean NTFS and ext4, no active marker, intact fstab", flush=True)


if __name__ == "__main__":
    if not (SYSTEM / "usr/lib/systemd/systemd-shutdown").exists():
        raise SystemExit("missing Mint systemd fixture")
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        token = provision()
        boot("PASS original advanced menu", choice=2)
        boot("PASS Windows EFI route", choice=0)
        boot("PASS 09 - first user write", True)
        check_clean(token)
        boot("PASS 09 - previous user data verified", True, clock=CHANGED)
        check_clean(token)
        lab.boot("Mint's own local RTC adjustment after timezone change",
                 "PASS 08 - copied root running", clock=CHANGED)
        for path, error in (("hiberfil.sys", "Hibernation file present."),
                            ("HibERfIL.sYs", "Hibernation file present."),
                            (f"Unsplit-{token}/active09", "Previous session did not close cleanly."),
                            (f"Unsplit-{token}/complete", "Missing or incomplete trial.")):
            shutil.copyfile("seed", "unsafe")
            run("ntfscp", "-f", "unsafe", "PAIR.ID", "/" + path)
            lab.reset_windows("unsafe")
            boot(error)
        sized("oversized", 1)
        shutil.copyfile("seed", "unsafe")
        run("ntfscp", "-f", "unsafe", "oversized", f"/Unsplit-{token}/evidence.json")
        lab.reset_windows("unsafe")
        boot("Invalid migration evidence file.")
        sized("padding", 155)
        shutil.copyfile("seed", "unsafe")
        run("ntfscp", "-f", "unsafe", "padding", "/padding")
        lab.reset_windows("unsafe")
        boot("Free another")
        for cmd, error in ((("debugfs", "-w", "-R", "rm /etc/localtime", "ext"),
                            "Cannot initialize time from migrated Mint. No writes."),
                           (("debugfs", "-w", "-R", "set_super_value state 0", "ext"), "Unclean ext4."),
                           (("tune2fs", "-U", "random", "ext"), "Wrong image identity.")):
            shutil.copyfile("seed", "unsafe")
            extract("seed", f"/Unsplit-{token}/mint.ext4", "ext")
            run(*cmd)
            run("ntfscp", "-f", "unsafe", "ext", f"/Unsplit-{token}/mint.ext4")
            lab.reset_windows("unsafe")
            boot(error)
        lab.reset_windows()
        boot("Missing or incomplete trial.")
        lab.reset_windows("seed")
        run("sfdisk", "--part-uuid", "disk", "4", "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
        boot("Disk or partition mismatch.")
