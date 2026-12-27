"""Exercise NTFS and ext4 on private tmpfs. No device or path arguments."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

MIB = 1 << 20
PAYLOAD = 32 * MIB


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*argv):
    return subprocess.check_output(argv, stdin=subprocess.DEVNULL, text=True).strip()


def filesystem(path):
    return run("findmnt", "-rn", "-M", path, "-o", "FSTYPE")


def verify_file(image, parent):
    info = image.lstat()
    require(image.resolve(strict=True) == image and image.parent == parent and
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
            info.st_dev == parent.stat().st_dev, "expected private regular file")


def create(parent, name, size):
    image = parent / name
    with image.open("xb") as f:
        f.truncate(size)
    verify_file(image, parent)
    return image


def verify_mount(target, image, fstype):
    if fstype == "ntfs-3g":
        require(filesystem(target) in ("fuse", "fuseblk", "fuse.ntfs-3g") and
                run("findmnt", "-rn", "-M", target, "-o", "SOURCE") == str(image),
                "wrong FUSE mount")
        return
    device = target.stat().st_dev
    require(os.major(device) == 7 and filesystem(target) == fstype, "wrong loop mount")
    loop = Path("/sys/dev/block") / f"7:{os.minor(device)}" / "loop"
    require((loop / "backing_file").read_text().strip() == str(image) and
            (loop / "autoclear").read_text().strip() == "1", "unexpected backing file")


@contextmanager
def mounted(image, folder, fstype, options):
    verify_file(image, image.parent)
    require(not os.path.ismount(folder) and not any(folder.iterdir()), "mountpoint in use")
    flags = "nodev,nosuid,noexec,noatime," + options
    if fstype == "ntfs-3g":
        run("ntfs-3g", "-o", "norecover," + flags, image, folder)
    else:
        if fstype == "ntfs3" and options == "rw":
            flags += ",sparse"
        run("mount", "-in", "-t", fstype, "-o", "loop," + flags, image, folder)
    try:
        verify_mount(folder, image, fstype)
        yield
    finally:
        run("umount", "-in", folder)


def free(path):
    stats = os.statvfs(path)
    return stats.f_bavail * stats.f_frsize


def check_space(before, after, trimmed):
    require(before - after >= PAYLOAD, "NTFS did not account for the ext4 write")
    require(trimmed - after >= PAYLOAD - MIB, "discard returned too little space")


def driver(config):
    return "ntfs-3g" if re.search(r"^blacklist\s+ntfs3\s*$", config, re.M) else "ntfs3"


def exercise(work):
    ntfs = driver(run("modprobe", "-c"))
    print(f"Scratch NTFS driver={ntfs}", flush=True)
    outer, inner = work / "outer", work / "inner"
    outer.mkdir()
    inner.mkdir()
    host = create(work, "scratch.ntfs", 256 * MIB)
    run("mkntfs", "-Q", "-F", "-s", "512", "-c", "4096", "-p", "0", "-H", "255",
        "-S", "63", host)
    guest = outer / "root.ext4"
    sample = inner / "sample"
    marker = os.urandom(4096)
    with mounted(host, outer, ntfs, "rw"):
        (outer / "keep").write_bytes(marker)
        create(outer, guest.name, 160 * MIB)
        require(guest.stat().st_blocks * 512 < MIB, "image is not sparse")
        run("mke2fs", "-q", "-t", "ext4", "-b", "4096", "-E",
            "nodiscard,lazy_itable_init=0,lazy_journal_init=0", guest)
        with mounted(guest, inner, "ext4", "rw"):
            (inner / "keep").write_bytes(marker)
        before = free(outer)
        with mounted(guest, inner, "ext4", "rw"):
            data = os.urandom(PAYLOAD)
            expected = hashlib.sha256(data).digest()
            with sample.open("xb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
        after = free(outer)
        print(f"NTFS free bytes before={before} after={after}", flush=True)

    # Reopen both filesystems before checking data.
    run("ntfs-3g.probe", "--readonly", host)
    with mounted(host, outer, ntfs, "rw"):
        require((outer / "keep").read_bytes() == marker, "NTFS marker changed")
        verify_file(guest, outer)
        run("e2fsck", "-fn", guest)
        with mounted(guest, inner, "ext4", "rw"):
            require(hashlib.sha256(sample.read_bytes()).digest() == expected, "payload changed")
            sample.unlink()
            run("sync", "-f", inner)
            verify_mount(outer, host, ntfs)
            verify_mount(inner, guest, "ext4")
            print(run("fstrim", "-v", inner).split(":", 1)[-1].strip(), flush=True)
        trimmed = free(outer)
        print(f"NTFS free bytes after trim={trimmed}", flush=True)

    run("ntfs-3g.probe", "--readonly", host)
    with mounted(host, outer, ntfs, "ro"):
        require((outer / "keep").read_bytes() == marker, "outer marker changed")
        verify_file(guest, outer)
        run("e2fsck", "-fn", guest)
        with mounted(guest, inner, "ext4", "ro,noload"):
            require((inner / "keep").read_bytes() == marker and not sample.exists(),
                    "final ext4 state mismatch")
        reopened = free(outer)
        print(f"PASS SHA-256, markers and e2fsck. NTFS free bytes after remount={reopened}",
              flush=True)
        check_space(before, after, reopened)


def main():
    require(os.geteuid() == 0 and sys.argv == ["-"] and os.getenv("INVOCATION_ID"),
            "use the ram-check wrapper")
    os.environ.update(PATH="/usr/sbin:/usr/bin:/sbin:/bin", LC_ALL="C")
    os.umask(0o077)
    require(not os.path.samefile("/proc/self/ns/mnt", "/proc/1/ns/mnt") and
            run("findmnt", "-rn", "-M", "/run", "-o", "PROPAGATION") == "private" and
            filesystem("/run") == "tmpfs", "a private mount namespace with tmpfs /run is required")
    available, = (int(s.split()[1]) for s in Path("/proc/meminfo").read_text().splitlines()
                  if s.startswith("MemAvailable:"))
    require(available >= 2 * 1024 * 1024, "need 2 GiB available RAM")
    work = Path(tempfile.mkdtemp(dir="/run", prefix="unsplit-ram-"))
    try:
        run("mount", "-in", "-t", "tmpfs", "-o",
            "size=320M,mode=0700,noswap,nodev,nosuid,noexec", "tmpfs", work)
        try:
            require(filesystem(work) == "tmpfs" and work.stat().st_dev != work.parent.stat().st_dev,
                    "private RAM filesystem missing")
            exercise(work)
        finally:
            run("umount", "-in", work)
    finally:
        work.rmdir()
    print("PASS RAM-only NTFS/ext4 allocation, remount, SHA-256, discard and offline checks")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"CHECK {error}")
