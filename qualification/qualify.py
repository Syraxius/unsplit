"""Local Linux inventory and persisted-file qualification. No device writes or network."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys

MIB = 1024 * 1024
SIZE = 32 * MIB
MARKER = b"unsplit-qualification-v1\n"
FILES = {"format", "sample", "digest", "pending", "pending.digest", "session"}
EFI = "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def inventory(root=Path("/")):
    def read(path):
        try:
            return (root / path).read_text(errors="replace").strip()
        except OSError:
            return ""

    # Match fixed categories only. Never export arbitrary DMI strings.
    cpu = read("proc/cpuinfo")
    dmi = read("sys/class/dmi/id/product_name").upper()
    vendor = read("sys/class/dmi/id/sys_vendor").upper()
    model = "other"
    if "GU604VI" in dmi and "ASUS" in vendor:
        model = "ASUS GU604VI"
    elif "QEMU" in vendor or "KVM" in dmi:
        model = "virtual"
    def firmware_flag(name):
        try:
            flag = (root / "sys/firmware/efi/efivars" / EFI.replace("SecureBoot", name)).read_bytes()
        except OSError:
            return "unknown"
        return {0: "off", 1: "on"}.get(flag[4], "unknown") if len(flag) == 5 else "unknown"
    tpm = read("sys/class/tpm/tpm0/tpm_version_major")
    kernel = re.match(r"^\d+\.\d+\.\d+", read("proc/sys/kernel/osrelease"))
    block = root / "sys/block"
    kinds = {kind for pattern, kind in (("nvme*n*", "NVMe"), ("sd*", "SCSI/SATA/USB"),
                                        ("vd*", "virtio")) if any(block.glob(pattern))}
    return {"schema": 1, "model": model, "secure_boot": firmware_flag("SecureBoot"),
            "setup_mode": firmware_flag("SetupMode"),
            "firmware": "UEFI" if (root / "sys/firmware/efi").is_dir() else "unknown",
            "cpu": "Intel" if "GenuineIntel" in cpu else "AMD" if "AuthenticAMD" in cpu else "other",
            "tpm_major": tpm if tpm in ("1", "2") else "unknown",
            "storage_seen": sorted(kinds), "kernel": kernel[0] if kernel else "unknown"}


def write_new(path, data):
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def validate(folder):
    require(folder.is_absolute() and folder.resolve() == folder, "use a direct directory path")
    mode = folder.lstat()
    require(stat.S_ISDIR(mode.st_mode) and mode.st_uid == os.geteuid()
            and mode.st_mode & 0o077 == 0, "private, owned directory required")
    return mode


@contextlib.contextmanager
def locked(folder, new=False):
    original = validate(folder)
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require(os.path.samestat(original, os.fstat(fd)), "test directory changed")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = Path(f"/proc/self/fd/{fd}")
        children = list(folder.iterdir())
        for p in children:
            s = p.lstat()
            require(p.name in FILES and stat.S_ISREG(s.st_mode) and s.st_nlink == 1
                    and s.st_uid == os.geteuid(), "unexpected file in test directory")
        if new:
            require(not children, "new directory required")
        else:
            marker = folder / "format"
            require(marker.stat().st_size == len(MARKER) and marker.read_bytes() == MARKER,
                    "unrecognized test directory")
        yield fd
    finally:
        os.close(fd)


def checksum(path):
    require(path.stat().st_size == SIZE, "sample truncated or oversized")
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def session_tag(sample_digest, source=Path("/proc/sys/kernel/random/boot_id")):
    """Compare kernel sessions locally, using a different salt for every test."""
    try:
        token = source.read_text().strip()
    except OSError:
        return None
    if not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", token):
        return None
    return hashlib.sha256((sample_digest + token).encode("ascii")).hexdigest()


def session_change(folder):
    saved = folder / "session"
    if not saved.exists():
        return "unknown"
    require(saved.stat().st_size == 64, "invalid session record")
    previous = saved.read_text()
    require(re.fullmatch("[0-9a-f]{64}", previous), "invalid session record")
    current = session_tag((folder / "digest").read_text())
    if not current:
        return "unknown"
    return "changed" if previous != current else "same"


def verify(folder):
    sample, digest = folder / "sample", folder / "digest"
    require(digest.stat().st_size == 64 and checksum(sample) == digest.read_text(),
            "sample integrity check failed")


def run(action, folder=None, confirm=False):
    if action == "inspect":
        return inventory()
    require(".." not in Path(folder).parts, "use a path without parent traversal")
    target = Path(os.path.abspath(folder))
    if action == "prepare":
        require(target.parent.resolve() == target.parent, "linked parent refused")
        target.mkdir(mode=0o700)
    with locked(target, new=action == "prepare") as fd:
        folder = Path(f"/proc/self/fd/{fd}")
        sample, digest = folder / "sample", folder / "digest"
        data, receipt = folder / "pending", folder / "pending.digest"
        session = folder / "session"
        if action == "prepare":
            write_new(folder / "format", MARKER)
        elif action == "test":
            require(not any(p.exists() for p in [sample, digest, data, receipt, session]),
                    "test already started, use recover or report")
            require(shutil.disk_usage(folder).free >= 1024 * MIB + SIZE, "insufficient free space")
            payload = os.urandom(SIZE)
            expected = hashlib.sha256(payload).hexdigest()
            write_new(data, payload)
            require(checksum(data) == expected, "write verification failed")
            tag = session_tag(expected)
            if tag:
                write_new(session, tag.encode("ascii"))
            write_new(receipt, expected.encode("ascii"))
            os.fsync(fd)
            data.rename(sample)
            os.fsync(fd)
            receipt.rename(digest)
            os.fsync(fd)
            verify(folder)
        elif action == "recover":
            if digest.exists():
                require(not data.exists() and not receipt.exists(), "conflicting records")
                verify(folder)
            elif receipt.exists() and receipt.stat().st_size == 64:
                require(sample.exists() != data.exists(), "ambiguous test state")
                require(checksum(sample if sample.exists() else data) == receipt.read_text(),
                        "pending file failed verification")
                if data.exists():
                    data.rename(sample)
                    os.fsync(fd)
                receipt.rename(digest)
                os.fsync(fd)
                verify(folder)
            else:
                require(not sample.exists(), "incomplete committed state")
                data.unlink(missing_ok=True)
                receipt.unlink(missing_ok=True)
                session.unlink(missing_ok=True)
                os.fsync(fd)
                return {"status": "no committed sample"}
        elif action == "report":
            require(not data.exists() and not receipt.exists(), "use recover before reporting")
            verify(folder)
            return {"inventory": inventory(), "sample_bytes": SIZE, "integrity": "passed",
                    "kernel_session": session_change(folder),
                    "production_qualification": "untested"}
        elif action == "cleanup":
            require(confirm, "cleanup requires --confirm")
            for name in sorted(FILES - {"format"}):
                (folder / name).unlink(missing_ok=True)
            (folder / "format").unlink()
            os.fsync(fd)
            require(os.path.samestat(target.lstat(), os.fstat(fd)), "test directory moved")
            target.rmdir()
        else:
            raise ValueError("unknown action")
        os.fsync(fd)
        return {"status": "ok", "action": action}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("inspect", "prepare", "test", "recover", "report", "cleanup"):
        cmd = actions.add_parser(action)
        if action != "inspect":
            cmd.add_argument("workspace", type=Path)
        if action == "cleanup":
            cmd.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        require(os.geteuid() != 0 or args.action == "inspect", "use an ordinary account")
        out = run(args.action, getattr(args, "workspace", None), getattr(args, "confirm", False))
    except (ValueError, OSError) as exc:
        print("Refused:", exc if isinstance(exc, ValueError) else exc.strerror, file=sys.stderr)
        return 1
    print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
