"""Build a private removable diagnostic from the pinned Ubuntu kernel packages."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

RELEASE = "7.0.0-44-generic"
KERNEL_SHA = "b9bf9d1463a63a53512e473f3589e66097eb6d40981d6059af231b6ef251a3b9"
MODULES = {
    "vmd": "b493d4232d4eba8434d6f7a67817e8d6cbed9ce91c1d3ec579d8f95d9a527305",
    "hkdf": "8fc09d522135d26dab1d1979a57c363879de3881038530225c71f36c7ee6ec4d",
    "nvme-auth": "0e5e487def2ddd6d6e63e1619c7089dec70525932544cf60b9f9b54be74807b6",  # gitleaks:allow kernel module SHA-256
    "nvme-keyring": "ccbc58a226d864a2d6fa00da416e4dd8d6dccb526a79592ee7f2bfc3749e9867",
    "nvme-core": "84a8effb41be4ad347e0dec21006ca678cfed8ebebec48aa724133a0d00e97d8",
    "nvme": "894f9f53547e253dd85dd0c465c98c6fd3f55936d68da68bc5b8f72b6c237b47",
    "ntfs3": "cf73441b078ddc53bb1eeeb2c9c19905eba27280589a5749d3097b2ec475db32",
}
CMDLINE = ("ro noresume rdinit=/init efi=noruntime module.sig_enforce=1 "
           "console=tty0 quiet loglevel=3 panic=0")
SOURCE = Path(__file__).resolve().with_name("init.c")
USB_MODULES = {
    "usb-storage": "e632887015a3157e40d1c117ace2b9df26a454900d8977d63c975c8e7fc3b4fb",
    "uas": "fcd045164a4902c87d79b9d613a889dca069d7e12cc4f359abbf5674b6ecdc55",
    "nls_iso8859-1": "2a612e71e1385fe4ce2ee3e2198e06810a90b5cd29432e9beba87fac10260647",
    "ntfs3": MODULES["ntfs3"],
}

DESKTOP_MODULES = {
    **USB_MODULES,
    "hid": "fc78b1ed290ab4a7a2fafa27385f0d3b4232fbdb1166ebd56cd9c7f1610999f7",
    "hid-generic": "cb1cdc71cef6cb64dca0da2bd1803a77d00277c7db989d773d785a6a221a996e",
    "usbhid": "3ba02eacf77a50f3c4753dea90c5896a3c6473885398d4b6a532fb2da925e124",
}


def checked(path, expected):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("regular input required")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("unexpected input " + path.name)
    return data


def initramfs(program, modules, scratch=None, *, cycle_lab=False, pair=None, system_hash=None, desktop=False):
    """Boot check 01 has only consoles. Check 02 also has two private loops."""
    if desktop and system_hash is None:
        raise ValueError("desktop requires a pinned root")
    if system_hash is not None and (pair is None or len(system_hash) != 32):
        raise ValueError("system image requires pairing and a SHA-256 digest")
    archive = bytearray()

    def add(name, mode, data=b"", device=(0, 0)):
        entry = name.encode("ascii") + b"\0"
        fields = (len(archive) + 1, mode, 0, 0, 1, 0, len(data), 0, 0, *device, len(entry), 0)
        archive.extend(b"070701" + b"".join(b"%08x" % n for n in fields))
        for chunk in (entry, data):
            archive.extend(chunk)
            archive.extend(bytes(-len(archive) % 4))

    for folder in ("dev", "sys", "proc", "drivers"):
        add(folder, stat.S_IFDIR | 0o755)
    add("dev/console", stat.S_IFCHR | 0o600, device=(5, 1))
    add("dev/ttyS0", stat.S_IFCHR | 0o600, device=(4, 64))
    add("init", stat.S_IFREG | 0o500, program)
    add("unsplit-probe", stat.S_IFREG | 0o400)
    if scratch is not None or pair is not None:
        for folder in ("outer", "inner"):
            add(folder, stat.S_IFDIR | 0o700)
        for number in (0, 1):
            add(f"dev/loop{number}", stat.S_IFBLK | 0o600, device=(7, number))
        if pair is not None:
            if len(pair) != 32 or cycle_lab or scratch is not None:
                raise ValueError("invalid USB pairing")
            add("usb", stat.S_IFDIR | 0o700)
            add("pair.id", stat.S_IFREG | 0o400, pair)
            if system_hash is not None:
                add("system", stat.S_IFDIR | 0o700)
                add("system.sha", stat.S_IFREG | 0o400, system_hash)
                add("dev/loop2", stat.S_IFBLK | 0o600, device=(7, 2))
        else:
            for name in (("blank.ext4", "journal.map") if cycle_lab else ("blank.ntfs", "blank.ext4")):
                add(name, stat.S_IFREG | 0o600, (scratch / name).read_bytes())
    names = MODULES if scratch is None or cycle_lab else ("ntfs3",)
    if pair is not None:
        names = DESKTOP_MODULES if desktop else USB_MODULES
    for name in names:
        add("drivers/" + name + ".ko", stat.S_IFREG | 0o400, modules[name])
    add("TRAILER!!!", 0)
    return bytes(archive)


def templates(folder, pool_mib=256):
    for name, size in (("blank.ntfs", pool_mib), ("blank.ext4", 160)):
        with (folder / name).open("xb") as f:
            f.truncate(size * 1024**2)
    subprocess.run(["mkntfs", "-Q", "-F", "-s", "512", "-c", "4096", "-p", "0", "-H", "255",
                    "-S", "63", folder / "blank.ntfs"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["mke2fs", "-q", "-t", "ext4", "-b", "4096", "-E",
                    "nodiscard,lazy_itable_init=0,lazy_journal_init=0", folder / "blank.ext4"],
                   check=True)


def build(kernel, directory, target, storage=False, *, pair=None, system_hash=None, desktop=False, share=False):
    if share and not desktop:
        raise ValueError("shared space check requires desktop")
    if desktop and (system_hash is None or pair is None or storage):
        raise ValueError("desktop requires paired USB and pinned root")
    if os.geteuid() == 0:
        raise ValueError("build as an ordinary user")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="unsplit-diagnostic-") as work:
        tmp = Path(work)
        (tmp / "kernel").write_bytes(checked(kernel, KERNEL_SHA))
        drivers = {}
        allowed = DESKTOP_MODULES if desktop else USB_MODULES if pair is not None else MODULES
        for name, expected in allowed.items():
            if storage and name != "ntfs3":
                continue
            path, = directory.rglob(name + ".ko.zst")
            drivers[name] = subprocess.check_output(["zstd", "-qd", "-c"], input=checked(path, expected))
        program = tmp / "init"
        userspace = system_hash is not None
        subprocess.run(["cc", "-Os", "-static", "-s", "-Wall", "-Wextra", "-Werror", "-std=c11",
                        f'-DTARGET_RELEASE="{RELEASE}"', *(["-DSTORAGE_CHECK"] if storage else []),
                        *(["-DSTORAGE_CHECK", "-DPERSIST_CHECK"] if pair is not None else []),
                        *(["-DSYSTEM_CHECK"] if userspace else []),
                        *(["-DDESKTOP_CHECK"] if desktop else []),
                        *(["-DSHARE_CHECK"] if share else []),
                        SOURCE, "-o", program, *(["-lcrypto"] if userspace else [])], check=True)
        if storage:
            templates(tmp)
        archive = initramfs(program.read_bytes(), drivers, tmp if storage else None,
                            pair=pair, system_hash=system_hash, desktop=desktop)
        (tmp / "initrd").write_bytes(subprocess.check_output(["zstd", "-q", "-6", "-c"], input=archive))
        ukify = shutil.which("ukify") or "/usr/lib/systemd/ukify"
        image = tmp / "BOOTX64.EFI"
        subprocess.run([ukify, "build", "--config=/dev/null", "--no-sign-kernel",
                        "--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub",
                        "--linux", tmp / "kernel", "--initrd", tmp / "initrd",
                        "--uname", RELEASE, "--cmdline", CMDLINE, "--os-release", "ID=unsplit-probe",
                        "--output", image], check=True)
        data = image.read_bytes()
        target.mkdir(mode=0o700)
        boot = target / "EFI" / "BOOT"
        boot.mkdir(parents=True)
        with (boot / image.name).open("xb") as out:
            out.write(data)
        digest = hashlib.sha256(data).hexdigest()
        (target / "SHA256SUMS").write_text(f"{digest}  EFI/BOOT/BOOTX64.EFI\n")
        print("Diagnostic", len(data), "bytes", digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="new private output directory on the build host")
    parser.add_argument("--kernel", type=Path, default=Path("/boot/vmlinuz-" + RELEASE))
    parser.add_argument("--modules", type=Path, default=Path("/lib/modules") / RELEASE / "kernel")
    parser.add_argument("--storage", action="store_true", help="build the RAM-only storage test 02")
    args = parser.parse_args()
    build(args.kernel, args.modules, args.target, args.storage)
