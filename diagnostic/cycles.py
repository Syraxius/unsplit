"""Persist ext4 samples across separate QEMU boots on a disposable NTFS image."""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from . import build, desktop
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build
    import desktop

MIB = 1024**2
ALPINE_SHA = "2d7f46af9b7e86ad64ebeba3fe9b75b62dd5b259e708afb2ab21268f627696e5"


def receipt(output, previous, following, pool_mib=256):
    rows = re.findall(r"^CYCLE (\d+) (\d+) (\d+) (\d+)$", output, re.M)
    if len(rows) != 1 or output.splitlines().count("LAB PASS") != 1 or "CHECK" in output:
        raise ValueError("invalid guest receipt\n" + output[-1200:])
    old, new, free, written = map(int, rows[0])
    if ((old, new) != (previous, following) or not 0 <= written <= free <= pool_mib*MIB or
            (new and free - written < 31*MIB) or (not new and free != written)):
        raise ValueError(f"unexpected cycle or allocation {rows[0]}")
    return free, written


def journal_map(blocks):
    # The lab formats a fixed 160 MiB ext4 filesystem with 4096-byte blocks.
    mask = bytearray(160*MIB // 4096)
    if not blocks:
        raise ValueError("missing ext4 journal")
    for block in blocks:
        if not 0 < block < len(mask) or mask[block]:
            raise ValueError("invalid ext4 journal mapping")
        mask[block] = 1
    return mask


def prepare(folder, kernel, modules, sparse_journal, graphical=False):
    (folder / "kernel").write_bytes(build.checked(kernel, build.KERNEL_SHA))
    drivers = {}
    for name, expected in build.MODULES.items():
        path, = modules.rglob(name + ".ko.zst")
        drivers[name] = subprocess.check_output(["zstd", "-qdc"], input=build.checked(path, expected))
    build.templates(folder, 512 if graphical else 256)
    blocks = subprocess.check_output(["debugfs", "-R", "blocks <8>", "blank.ext4"],
                                     cwd=folder, text=True).split()
    mask = journal_map([int(b) for b in blocks])
    print(f"journal_blocks={sum(mask)} sparse_journal={sparse_journal}", flush=True)
    (folder / "journal.map").write_bytes(bytes(len(mask)) if sparse_journal else mask)
    (folder / "tag").write_bytes(b"UNSPLIT-CYCLES-v1\n")
    subprocess.run(["ntfscp", "blank.ntfs", "tag", "/UNSPLIT.LAB"], cwd=folder, check=True)
    subprocess.run(["cc", "-Os", "-static", "-s", "-Wall", "-Wextra", "-Werror", "-std=c11",
                    "-DSTORAGE_CHECK", "-DCYCLE_LAB", *(["-DDESKTOP_CHECK"] if graphical else []),
                    build.SOURCE, "-o", "init"], cwd=folder, check=True)
    archive = build.initramfs((folder / "init").read_bytes(), drivers, folder, cycle_lab=True)
    (folder / "initrd").write_bytes(subprocess.check_output(["zstd", "-q", "-6", "-c"], input=archive))


def boot(folder, previous, following, graphical=False):
    options = (f"console=ttyS0 quiet panic=-1 noresume rdinit=/init module.sig_enforce=1 "
               f"unsplit.lab={previous},{following}")
    data = subprocess.run([
        "qemu-system-x86_64", "-machine", "q35,accel=kvm", "-cpu", "host", "-m", "1536", "-smp", "2",
        "-nodefaults", "-no-reboot", "-display", "none", "-serial", "stdio", "-monitor", "none",
        "-nic", "none", "-kernel", "kernel", "-initrd", "initrd", "-append", options,
        "-drive", "file=blank.ntfs,format=raw,if=none,id=fixture",
        "-device", "nvme,drive=fixture,serial=UNSPLIT-CYCLES"],
        cwd=folder, check=True, timeout=60, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        text=True, errors="replace")
    return receipt(data.stdout, previous, following, 512 if graphical else 256)


def alpine_root(folder, archive):
    # Only unpack the pinned Alpine 3.22.8 x86-64 minirootfs. Its absolute
    # symlinks are intended for the guest. Do not execute anything from it.
    data = build.checked(archive, ALPINE_SHA)
    tree = folder / "system"
    tree.mkdir()
    subprocess.run(["tar", "--no-same-owner", "--same-permissions", "-xf", "-"],
                   input=gzip.decompress(data), cwd=tree, check=True)
    # Replace the BusyBox init symlink itself, never its target.
    init = tree / "sbin/init"
    if init.readlink() != Path("/bin/busybox"):
        raise ValueError("unexpected Alpine init")
    init.unlink()
    init.write_bytes(Path(__file__).with_name("alpine-session").read_bytes())
    init.chmod(0o755)
    image = folder / "alpine.ext4"
    with image.open("xb") as output:
        output.truncate(64 * MIB)
    subprocess.run(["mke2fs", "-q", "-t", "ext4", "-b", "4096", "-d", tree,
                    "-E", "nodiscard,lazy_itable_init=0,lazy_journal_init=0,root_owner=0:0",
                    image], check=True)
    subprocess.run(["e2fsck", "-fn", image], check=True)
    subprocess.run(["ntfscp", "blank.ntfs", "alpine.ext4", "/alpine.ext4"], cwd=folder, check=True)
    return hashlib.sha256(image.read_bytes()).digest()


def run(kernel, modules, count, sparse_journal, usb=None, alpine=None, packages=None, share=False):
    graphical = packages is not None
    if share and not graphical:
        raise ValueError("--share requires --desktop")
    if (graphical and alpine is not None) or ((graphical or alpine is not None) and usb is None):
        raise ValueError("select one userspace and a new USB build directory")
    if os.geteuid() == 0 or not os.access("/dev/kvm", os.R_OK | os.W_OK) or not 1 <= count <= 1000:
        raise ValueError("need an ordinary KVM account and 1 to 1000 cycles")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="unsplit-cycles-") as tmp:
        folder = Path(tmp)
        prepare(folder, kernel, modules, sparse_journal, graphical)
        readings = []
        for i in range(count + 1):
            free, written = boot(folder, i, i+1 if i < count else 0, graphical)
            print(f"boot={i+1} checked={i} free={free} after={written}", flush=True)
            if i and free - last < 31*MIB:
                raise ValueError("insufficient return after TRIM")
            readings.append(free)
            last = written
        subprocess.run(["ntfs-3g.probe", "--readonly", "blank.ntfs"], cwd=folder, check=True)
        with (folder / "final.ext4").open("xb") as out:
            subprocess.run(["ntfscat", "blank.ntfs", "/root.ext4"], cwd=folder, stdout=out, check=True)
        subprocess.run(["e2fsck", "-fn", "final.ext4"], cwd=folder, check=True)
        print(f"cycles={count} final_gap={readings[0]-readings[-1]} "
              f"min_after_trim={min(readings[1:])} max_after_trim={max(readings[1:])}")
        if readings[0] - min(readings[1:]) > MIB:
            raise ValueError("cumulative shortfall exceeded 1 MiB")
        print("PASS cross-boot verification, space return and offline ext4 check")
        if usb is not None:
            if sparse_journal or readings[0] != readings[-1]:
                raise ValueError("USB fixture needs a reserved journal and full space recovery")
            pair = os.urandom(32)
            (folder / "state").write_bytes(pair + b"A")
            subprocess.run(["ntfscp", "blank.ntfs", "state", "/USBTEST"], cwd=folder, check=True)
            digest = alpine_root(folder, alpine) if alpine else None
            if graphical:
                digest = desktop.create(folder, packages, share=share)
            build.build(kernel, modules, usb, pair=pair, system_hash=digest, desktop=graphical, share=share)
            check = usb / ("UNSPLIT6" if share else "UNSPLIT5" if graphical else "UNSPLIT4" if alpine else "UNSPLIT3")
            check.mkdir()
            for name, data in (("PAIR.ID", pair), ("POOL.IMG", (folder / "blank.ntfs").read_bytes())):
                with (check / name).open("xb") as output:
                    output.write(data)
            with (usb / "SHA256SUMS").open("a") as out:
                for path in sorted(check.iterdir()):
                    out.write(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {check.name}/{path.name}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--modules", type=Path, required=True)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--sparse-journal", action="store_true",
                        help="control run that skips zeroed journal blocks like check 02")
    parser.add_argument("--usb", type=Path, help="new private build directory for checks 03 through 05")
    parser.add_argument("--alpine", type=Path, help="use pinned Alpine minirootfs for check 04")
    parser.add_argument("--desktop", type=Path, help="Ubuntu package directory for desktop checks")
    parser.add_argument("--share", action="store_true", help="build the one-boot shared space check 06")
    args = parser.parse_args()
    run(args.kernel, args.modules, args.count, args.sparse_journal, args.usb, args.alpine, args.desktop, args.share)
