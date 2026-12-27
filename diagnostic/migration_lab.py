"""OVMF/KVM integration. Use a new working directory in an isolated build container."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from migration_kit import package
from repack_shutdown import extract
from trial_lab import Clock, KIT, SYSTEM, OVMF, MIB, fixture, run, sized

CHECK = r"""
trap 'echo FAIL-MIGRATION; $b poweroff -f' EXIT
$b grep -q '^/dev/loop0 / ext4 rw,' /proc/mounts
$b grep -q '^/dev/nvme0n1p3 /run/initramfs/outer ntfs3 rw,' /proc/mounts
$b grep -q '^/dev/loop0 / ext4 ' /etc/fstab
[ "$($b cat /sys/class/block/nvme0n1p6/ro)" = 1 ]
[ "$($b cat /sys/class/block/nvme0n1p1/ro)" = 1 ]
[ -s /run/unsplit-check/trees.json ]
[ -s /run/unsplit-capacity ]
cd /home/demo
[ "$($b stat -c %i data)" = "$($b stat -c %i hardlink)" ]
if [ -f /run/initramfs/outer/windows.data ] && [ "$($b stat -c %s /run/initramfs/outer/windows.data)" -gt 100000000 ]; then
    # Exercise the actual last writable extent, including root's reserved
    # ext4 blocks. This deliberately fills only the disposable VM filesystem.
    space=$($b stat -f -c %a /)
    if $b dd if=/dev/zero of=exhaust bs=1M count=420 conv=fsync; then exit 1; fi
    $b sync
    echo "Exhausted fixture $space $($b stat -c %s exhaust) $($b stat -f -c %a /) $($b stat -f -c %a /run/initramfs/outer)"
    [ "$($b stat -c %s exhaust)" -ge "$(((space-1024)*4096))" ]
    [ "$($b stat -f -c %a /)" -lt 512 ]
    [ "$($b stat -f -c %a /run/initramfs/outer)" -ge 32768 ]
    $b rm exhaust
    $b sync
    echo PASS-FULL
fi
if [ -f proof ]; then
    $b sha256sum -c proof
    echo PASS-RETURN
else
    $b su -s /bin/sh demo -c 'cd /home/demo && /bin/busybox sha256sum data >proof'
    echo PASS-FIRST
fi
/usr/bin/systemctl --no-block poweroff
trap - EXIT
exit 0
"""


def install_system():
    for binary in ("usr/lib/systemd/systemd-executor", "lib/x86_64-linux-gnu/libkmod.so.2",
                   "usr/lib/systemd/systemd", "usr/lib/systemd/systemd-shutdown", "usr/bin/systemctl"):
        for path in ["/" + binary] + re.findall(r"(/\S+)\s+\(0x", run("ldd", "/" + binary)):
            dst = SYSTEM / path.lstrip("/")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dst)
            dst.chmod(0o755)
    for name in ("poweroff.target", "systemd-poweroff.service", "shutdown.target", "umount.target",
                 "final.target", "exit.target", "reboot.target", "systemd-reboot.service"):
        path = Path("usr/lib/systemd/system") / name
        (SYSTEM / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile("/" + str(path), SYSTEM / path)
    (SYSTEM / "etc").mkdir()
    (SYSTEM / "etc/machine-id").touch()


def install(partition, image):
    with open("disk", "r+b") as disk, open(image, "rb") as src:
        disk.seek(parts[partition - 1]["start"] * 512)
        assert os.stat(image).st_size <= parts[partition - 1]["size"] * 512
        shutil.copyfileobj(src, disk)


def protect(include_windows):
    p = parts[2]
    with open("disk", "rb") as disk:
        h = hashlib.sha256()
        for i in range(768):
            if not include_windows and p["start"] <= i * 2048 < p["start"] + p["size"]:
                disk.seek(MIB, 1)
            else:
                h.update(disk.read(MIB))
        return h.digest()


def boot(label, expected, readonly=True):
    before = protect(readonly)
    shutil.copyfile(OVMF / "OVMF_VARS_4M.fd", "vars")
    cmd = ["qemu-system-x86_64", "-machine", "q35,accel=kvm", "-cpu", "host", "-rtc", clock.rtc(clock.now()),
           "-m", "2048", "-smp", "2", "-smbios", "type=1,product=UnsplitLab08",
           "-drive", f"if=pflash,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.fd",
           "-drive", "if=pflash,format=raw,file=vars",
           "-drive", "file=disk,if=none,id=nv,format=raw", "-device", "nvme,serial=LAB,drive=nv,bootindex=1",
           "-display", "none", "-serial", "stdio", "-no-reboot", "-nic", "none"]
    with open(label + ".log", "wb") as output:
        subprocess.run(cmd, stdout=output, stderr=subprocess.STDOUT, timeout=65, check=True)
    log = Path(label + ".log").read_text(errors="replace")
    assert before == protect(readonly), "write outside authorized NTFS region"
    assert expected in log and (readonly or "PASS 09 - clean ext4" in log), log[-1000:]
    print("PASS", label, flush=True)


def reset(age=None, fill=False):
    shutil.copyfile("windows", "stage")
    if age is not None:
        if not Path("arm").exists():
            Path("arm").write_text(token + " " + str(clock.now() - age))
        run("ntfscp", "stage", "arm", dest + ".arm")
    if fill:
        sized("fill", 140)
        run("ntfscp", "stage", "fill", "/filled")
    install(3, "stage")


def inspect():
    with open("disk", "rb") as disk, open("returned", "wb") as ntfs:
        disk.seek(parts[2]["start"] * 512)
        for _ in range(512):
            ntfs.write(disk.read(MIB))
    assert run("ntfscat", "returned", dest + "/complete") == token
    assert run("ntfscat", "returned", dest + "/closed") == Path("payload/pair.txt").read_text().splitlines()[3]
    assert "active09" not in run("ntfsls", "-p", dest, "returned").splitlines()
    trees = json.loads(run("ntfscat", "returned", dest + "/trees.json"))
    assert trees["source"]["hashes"] == trees["copy"]["hashes"]
    with open("returned.ext4", "wb") as image:
        subprocess.run(["ntfscat", "returned", dest + "/mint.ext4"], stdout=image, check=True)
    run("e2fsck", "-fn", "returned.ext4")
    receipt = Path("receipts")
    receipt.mkdir(exist_ok=True)
    shutil.copyfile("returned.ext4", receipt / "mint.ext4")
    for name in ("complete", "closed", "trees.json"):
        with (receipt / name).open("wb") as out:
            subprocess.run(["ntfscat", "returned", dest + "/" + name], stdout=out, check=True)
    subprocess.run(["mono", "adapter.exe", "returned"], check=True)


def install_grub(first=False):
    # Bind only the synthetic ESP. Use the same standalone GRUB and checksum
    # record as staging and exercise its actual Mint menu item via saved settings.
    grub = Path("staged/migratex64.efi" if first else "staged/unsplitx64.efi").read_bytes().replace(b"mint-09d.efi",b"mint-v19.efi")
    serial = run("blkid", "-p", "-s", "UUID", "-o", "value", "esp")
    for key, value in (("partid", parts[0]["uuid"].lower()), ("espid", serial)):
        match = re.search(rb'if \[ "\$' + key.encode() + rb'" = "([0-9a-fA-F-]+)"', grub)
        assert match and len(match[1]) == len(value)
        grub = grub[:match.start(1)] + value.encode() + grub[match.end(1):]
    Path("lab.efi").write_bytes(grub)
    run("mdel", "-i", "esp", "::/EFI/BOOT/BOOTX64.EFI")
    run("mcopy", "-i", "esp", "lab.efi", "::/EFI/BOOT/BOOTX64.EFI")
    if first:
        run("mmd", "-i", "esp", "::/EFI/Unsplit")
        run("mcopy", "-i", "esp", "staged/mint-v19.efi", "::/EFI/Unsplit/")
    else:
        run("grub-editenv", "staged/settings.env", "set", "us_os=mint", "us_wait=5", "us_remember=off", "us_last=none",
            "us_check=v1-mint-off-none-5-show-show")
        run("mcopy", "-i", "esp", "staged/settings.env", "::/EFI/Unsplit/")
    install(1, "esp")


def reclaim_fixture():
    # Synthetic NTFS, recovery stand-in and GPT. This is NOT a Windows recovery test.
    install(3, "returned")
    mint = parts[4]
    recovery = parts[3]
    length = 32 * MIB // 512
    end = mint["start"] + mint["size"]
    start = end - length
    run("sfdisk", "--delete", "disk", "5")
    run("sfdisk", "--delete", "disk", "4")
    run("sfdisk", "-N", "3", "--no-reread", "--wipe-partitions", "never", "disk",
        data=f"size={start - parts[2]['start']}\n")
    run("sfdisk", "-N", "4", "--no-reread", "--wipe-partitions", "never", "disk",
        data=f"start={start}, size={length}, type={recovery['type']}\n")
    run("sfdisk", "--verify", "disk")
    parts[:] = json.loads(run("sfdisk", "-J", "disk"))["partitiontable"]["partitions"]
    shutil.copyfile("returned", "grown")
    os.truncate("grown", parts[2]["size"] * 512)
    run("ntfsresize", "--force", "--no-action", "grown")
    run("ntfsresize", "--force", "grown")
    # ntfsresize requests a Windows check. Clear this only on our disposable surrogate.
    run("ntfsfix", "-d", "grown")
    install(3, "grown")
    sized("new-recovery", 32)
    run("mkntfs", "-FQ", "new-recovery")
    install(4, "new-recovery")
    boot("after-growth", "PASS-RETURN", False)
    assert "limit=520093696" in Path("after-growth.log").read_text()
    run("sfdisk", "--part-uuid", "disk", "7", "557ec172-3524-4de2-b026-1ada97935c60")
    boot("unexpected-oem", "Unexpected reclaimed layout")


if __name__ == "__main__":
    seed = Path(sys.argv[1]).resolve()
    work = Path(sys.argv[2])
    work.mkdir()
    os.chdir(work)
    clock = Clock("Asia/Singapore", 480, 480)
    # trial_lab computes its paths at import. Never populate preexisting directories.
    if KIT.exists() or SYSTEM.exists():
        raise ValueError("run from a fresh directory")
    extract(seed / "mint-09d.efi", KIT)
    (KIT / "kernel").symlink_to("linux")
    install_system()
    table, target = fixture(CHECK, clock, disk_only=True)
    parts = table["partitions"]
    token = package(seed, table, Path("payload"), fixture=target)
    dest = "/Unsplit-" + token
    sized("esp", 70)
    run("mkfs.vfat", "-F32", "esp")
    run("mmd", "-i", "esp", "::/EFI", "::/EFI/BOOT")
    run("mcopy", "-i", "esp", "payload/mint-09d.efi", "::/EFI/BOOT/BOOTX64.EFI")
    install(1, "esp")
    install(5, "mint")
    reset()
    boot("missing-approval", "No Windows migration approval")
    reset(90000)
    boot("expired", "Approval expired")
    Path("arm").unlink()
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "installer"))
    from firstboot import launcher
    first = launcher(Path("payload/unsplitx64.efi").read_bytes())
    Path("payload/migratex64.efi").write_bytes(first)
    with Path("payload/pair.txt").open("a") as manifest:
        manifest.write(hashlib.sha256(first).hexdigest()+"\n")
    run("mcs", "-sdk:4.7.2", "-warnaserror", "-r:System.Windows.Forms", "-r:System.Net.Http", "-r:System.Management",
        "-out:adapter.exe", repo / "tests/MigrationTests.cs",
        *(repo / "installer" / (f + ".cs") for f in ("Firmware", "Migration", "Management", "Capacity", "Storage", "MintMedia")))
    run("mono", "adapter.exe", "stage", str(clock.now()))
    reset(0, True)
    boot("space", "MiB on Windows")
    reset(0)
    install_grub(first=True)
    boot("copy", "PASS-FIRST", False)
    inspect()
    install_grub()
    boot("persistent", "PASS-RETURN", False)
    inspect()
    shutil.copyfile("returned", "clean")
    # Windows consumes space between sessions. Boot with less headroom,
    # then release most of that allocation and verify the reserve shrinks.
    def capacity(label):
        line = next(row for row in Path(label+".log").read_text().splitlines() if "CAPACITY bytes:" in row)
        values = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", line)}
        assert values["ntfs"]-values["ext4"] >= values["margin"] and values["available"] > 0
        return values
    normal = capacity("persistent")
    run("ntfscp", "returned", "fill", "/windows.data")
    install(3, "returned")
    boot("windows-wrote", "PASS-RETURN", False)
    assert "PASS-FULL" in Path("windows-wrote.log").read_text()
    inspect()
    reduced = capacity("windows-wrote")
    assert reduced["held"] > 0 and reduced["available"] < normal["available"] - 60*MIB
    sized("small", 1)
    run("ntfscp", "returned", "small", "/windows.data")
    install(3, "returned")
    boot("windows-released", "PASS-RETURN", False)
    inspect()
    assert capacity("windows-released")["available"] > reduced["available"] + 60*MIB
    shutil.copyfile("returned", "partial")
    run("ntfscp", "partial", "arm", dest + "/complete")
    install(3, "partial")
    boot("partial", "Missing or incomplete trial")
    run("ntfscp", "returned", "arm", dest + "/active09")
    install(3, "returned")
    boot("interrupted", "Previous session did not close cleanly")
    shutil.copyfile("clean", "returned")
    reclaim_fixture()
