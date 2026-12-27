"""Local, single-writer, whole-disk checkpoints for the VM lab.

Only CURRENT selects a bootable generation. Never infer the winner from a
directory timestamp. This module has no block-device or filesystem mount API.
"""
import contextlib
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import struct

if __package__:
    from .fixture import require
else:
    from fixture import require

MAGIC = "Unsplit image lab 1"
CHUNK = 1024 * 1024
ZERO = bytes(CHUNK)


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
            f"not a private regular file: {path}")


def directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid(), f"unsafe directory: {path}")


def flush_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def durable_write(path, content):
    with path.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def blocks(fd, size):
    """Yield logical 1 MiB chunks containing data, skipping filesystem holes."""
    start = 0
    while start < size:
        try:
            data = os.lseek(fd, start, os.SEEK_DATA)
        except OSError as exc:
            if exc.errno == errno.ENXIO:
                break
            raise
        start = data // CHUNK * CHUNK
        end = min(size, os.lseek(fd, data, os.SEEK_HOLE))
        while start < end:
            length = min(CHUNK, size - start)
            chunk = os.pread(fd, length, start)
            require(len(chunk) == length, "truncated checkpoint")
            if chunk != ZERO and (length == CHUNK or chunk != bytes(length)):
                yield start, chunk
            start += length


def digest(path, *, sync=False):
    # Frame nonzero chunks with their logical offsets. The result is independent
    # of whether a clone represents a zero range with allocated blocks or holes.
    regular(path)
    with path.open("rb") as stream:
        fd = stream.fileno()
        if sync:
            os.fsync(fd)
        size = os.fstat(fd).st_size
        result = hashlib.sha256(struct.pack("<Q", size))
        for offset, chunk in blocks(fd, size):
            result.update(struct.pack("<Q", offset))
            result.update(chunk)
        return result.hexdigest()


def clone(source, target):
    regular(source)
    with source.open("rb") as src, target.open("xb") as dst:
        try:
            fcntl.ioctl(dst, 0x40049409, src.fileno())  # FICLONE
            return
        except OSError as exc:
            if exc.errno not in (errno.EXDEV, errno.EOPNOTSUPP, errno.ENOTTY, errno.EINVAL):
                raise
        size = os.fstat(src.fileno()).st_size
        dst.truncate(size)
        for offset, chunk in blocks(src.fileno(), size):
            require(os.pwrite(dst.fileno(), chunk, offset) == len(chunk), "short checkpoint copy")


def files(folder):
    directory(folder)
    tpm = folder / "tpm"
    directory(tpm)
    require((tpm / "tpm2-00.permall").is_file(), "missing TPM state")
    return [folder / "disk.raw", folder / "fallback.efi", *sorted(tpm.iterdir())]


def fingerprints(folder, *, sync=False):
    return {str(p.relative_to(folder)): digest(p, sync=sync) for p in files(folder)}


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pack(record):
    return encode({"record": record, "sha256": hashlib.sha256(encode(record)).hexdigest()})


def unpack(path):
    regular(path)
    obj = json.loads(path.read_bytes())
    require(isinstance(obj, dict) and "record" in obj and pack(obj["record"]) == encode(obj),
            "invalid checkpoint manifest")
    return obj["record"]


class Store:
    def __init__(self, root):
        self.root = root.absolute()
        self.pointer = self.root / "CURRENT"

    @contextlib.contextmanager
    def locked(self, *, create=False):
        if create:
            self.root.mkdir(mode=0o700)
            flush_dir(self.root.parent)
        directory(self.root)
        require(self.root.stat().st_mode & 0o077 == 0, "workspace must be private (0700)")
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if create:
                durable_write(self.root / "FORMAT", pack([MAGIC, secrets.token_hex(16)]))
                flush_dir(self.root)
            magic, self.owner = unpack(self.root / "FORMAT")
            require(magic == MAGIC and re.fullmatch("[0-9a-f]{32}", self.owner), "wrong workspace")
            yield self
        finally:
            os.close(fd)

    def current(self):
        info = unpack(self.pointer)
        require(info["owner"] == self.owner and info["serial"] >= 1, "wrong workspace ID")
        for slot in [info["active"], info["previous"]]:
            if slot is not None:
                require(re.fullmatch(r"gen-[0-9a-f]{32}", slot["id"]) and
                        slot["mode"] in ("dual", "windows") and
                        re.fullmatch("[0-9a-f]{64}", slot["sentinel"]), "invalid generation")
        require(info["active"] is not None and (info["previous"] is None or
                info["active"]["id"] != info["previous"]["id"]),
                "bad checkpoint pair")
        return info

    def new(self):
        path = self.root / ("gen-" + secrets.token_hex(16))
        # Never expose a gen-* directory until OWNER is durable. A killed
        # creator can leave only an empty directory or a partial marker.
        stage = self.root / (".creating-" + self.owner + "-" + path.name)
        stage.mkdir(mode=0o700)
        try:
            durable_write(stage / "OWNER", self.owner.encode())
            flush_dir(stage)
            stage.rename(path)
        except OSError:
            (stage / "OWNER").unlink(missing_ok=True)
            stage.rmdir()
            raise
        flush_dir(self.root)
        return path

    def discard_creation_markers(self):
        prefix = ".creating-" + self.owner + "-gen-"
        for path in self.root.glob(prefix + "*"):
            require(re.fullmatch("[0-9a-f]{32}", path.name[len(prefix):]), "bad staging path")
            directory(path)
            marker = path / "OWNER"
            if list(path.iterdir()):
                require(list(path.iterdir()) == [marker], "unexpected staged content")
                regular(marker)
                require(marker.stat().st_size <= 32 and self.owner.encode().startswith(marker.read_bytes()),
                        "foreign staged owner")
                marker.unlink()
            path.rmdir()

    def owned(self, folder):
        require(folder.parent == self.root and re.fullmatch("gen-[0-9a-f]{32}", folder.name),
                "invalid generation path")
        directory(folder)
        regular(folder / "OWNER")
        require((folder / "OWNER").read_text() == self.owner, "foreign generation")

    def verify(self, slot):
        path = self.root / slot["id"]
        self.owned(path)
        require(fingerprints(path) == slot["files"], "disk, loader backup or TPM changed")
        require(digest(self.root / "maintenance.raw") == slot["maintenance"], "bad recovery media")
        return path

    def fork(self, slot):
        source = self.verify(slot)
        target = self.new()
        (target / "tpm").mkdir()
        for item in files(source):
            clone(item, target / item.relative_to(source))
        return target

    def publish(self, record):
        pending = self.root / "NEXT"
        durable_write(pending, pack(record))
        os.replace(pending, self.pointer)
        flush_dir(self.root)

    def commit(self, folder, mode, sentinel, old=None):
        self.owned(folder)
        require(mode in ("dual", "windows") and re.fullmatch("[0-9a-f]{64}", sentinel),
                "invalid boot receipt")
        require(old == self.current() if old else not os.path.lexists(self.pointer),
                "stale transaction")
        if old:
            require(folder in self.garbage(old), "cannot commit a retained checkpoint")
        stamp = fingerprints(folder, sync=True)
        recovery = digest(self.root / "maintenance.raw", sync=True)
        if old:
            require(recovery == old["active"]["maintenance"], "recovery media changed")
        flush_dir(folder / "tpm")
        flush_dir(folder)
        flush_dir(self.root)
        slot = dict(id=folder.name, mode=mode, sentinel=sentinel, files=stamp, maintenance=recovery)
        self.publish(dict(owner=self.owner, serial=old["serial"] + 1 if old else 1,
                          active=slot, previous=old["active"] if old else None))

    def rollback(self):
        old = self.current()
        require(old["previous"] is not None, "no previous generation")
        self.verify(old["previous"])
        self.publish(dict(owner=self.owner, serial=old["serial"] + 1,
                          active=old["previous"], previous=old["active"]))

    def garbage(self, state):
        keep = {slot["id"] for slot in (state["active"], state["previous"]) if slot}
        return [path for path in self.root.glob("gen-*") if path.name not in keep]

    def discard(self, state):
        require(state == self.current(), "checkpoint changed")
        self.discard_creation_markers()
        for path in self.garbage(state):
            self.owned(path)
            shutil.rmtree(path)
        pending = self.root / "NEXT"
        if os.path.lexists(pending):
            regular(pending)
            pending.unlink()
        flush_dir(self.root)

    def recover(self):
        state = self.current()
        self.verify(state["active"])
        self.discard(state)
