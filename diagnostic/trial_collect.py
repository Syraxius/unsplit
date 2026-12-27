"""Stream the pinned Mint boot tools and a salted layout fingerprint to stdout.

Run on the original GU604VI Mint installation. Only read block metadata.
Never export a root tree, a raw device identifier or a key.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

RELEASE = "7.0.0-44-generic"
DISK = "/dev/nvme0n1"
TOOLS = """busybox rsync blkid blockdev losetup mke2fs e2fsck dumpe2fs ntfsinfo
ntfs-3g.probe mount umount df sha256sum cmp truncate sync""".split()
MODULES = """vmd nvme ntfs3 ext4 loop overlay nls_utf8 nls_iso8859_1 nls_cp437
vfat xhci_pci sd_mod usbhid hid_generic usb_storage uas ac""".split()


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def read(path):
    return Path(path).read_text().strip()


def identity(pair):
    def field(device, key):
        return run("blkid", "-p", "-s", key, "-o", "value", device).lower()

    ids = [pair, field(DISK, "PTUUID")]
    data = [pair, read("/sys/class/block/nvme0n1/size"), ids[1]]
    for i in range(1, 8):
        dev = DISK + "p" + str(i)
        base = "/sys/class/block/" + Path(dev).name
        ids.append(field(dev, "PART_ENTRY_UUID"))
        data.extend((read(base + "/start"), read(base + "/size"), ids[-1],
                     field(dev, "PART_ENTRY_TYPE")))
    for i, kind in (("3", "ntfs"), ("5", "ext4")):
        dev = DISK + "p" + i
        if field(dev, "TYPE") != kind:
            raise ValueError("unexpected filesystem")
        data.append(field(dev, "UUID"))
    return {
        "pair_sha256": pair,
        "disk_sha256": hashlib.sha256(":".join(ids).encode()).hexdigest(),
        "layout": hashlib.sha256(("\n".join(data) + "\n").encode()).hexdigest(),
    }


def collect(pair):
    os.environ.update(LC_ALL="C", PATH="/usr/sbin:/usr/bin:/sbin:/bin")
    if (not re.fullmatch("[a-f0-9]{64}", pair) or os.uname().release != RELEASE
            or read("/sys/class/dmi/id/product_name") != "ROG Zephyrus M16 GU604VI"
            or run("findmnt", "-rn", "-M", "/", "-o", "SOURCE") != DISK + "p5"
            or run("blockdev", "--getsize64", DISK) != "1024209543168"
            or any(line.split()[2] == read("/sys/class/block/nvme0n1p3/dev")
                   for line in read("/proc/self/mountinfo").splitlines())):
        raise SystemExit("unexpected or mounted target")
    meta = identity(pair)
    # Collect from a normal boot before any trial changes the installed state.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from manager.evidence import boot_snapshot
    meta["before"] = boot_snapshot()
    if meta["before"]["role"] != "original":
        raise ValueError("expected original Mint")
    files = {"kernel": "/boot/vmlinuz-" + RELEASE, "root/etc/mke2fs.conf": "/etc/mke2fs.conf"}
    for tool in TOOLS:
        path = shutil.which(tool)
        if not path:
            raise RuntimeError(tool)
        files["root/bin/" + tool] = path
        deps = subprocess.run(["ldd", path], capture_output=True, text=True)
        if "not found" in deps.stdout or (deps.returncode and tool != "busybox"):
            raise RuntimeError("missing libraries for " + tool)
        for lib in re.findall(r"(/\S+)\s+\(0x", deps.stdout):
            files["root" + lib] = lib
    modules = {}
    for mod in MODULES:
        for line in run("modprobe", "--show-depends", mod).splitlines():
            if line.startswith("builtin "):
                continue
            action, path = line.split()
            if action != "insmod" or not path.endswith(".ko.zst"):
                raise ValueError(line)
            modules["modules/" + Path(path).name] = path
    files.update(modules)
    meta["modules"] = list(modules)
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|", dereference=True) as archive:
        for arcname, path in files.items():
            if not Path(path).is_file():
                raise ValueError(path)
            archive.add(path, arcname, recursive=False)
        content = json.dumps(meta).encode()
        entry = tarfile.TarInfo("target.json")
        entry.size = len(content)
        archive.addfile(entry, io.BytesIO(content))


if __name__ == "__main__":
    collect(sys.argv[1])
