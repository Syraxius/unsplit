"""Private generations for the encrypted lab. Only a checked HEAD selects a VM."""
import contextlib
import fcntl
import os
from pathlib import Path
import re
import secrets
import stat

from windows.checkpoints import clone, digest, durable_write, flush_dir, pack, unpack, regular
from manager.plan import require

BASE = ("disk.raw", "vars.fd", "menu.raw", "tpm/tpm2-00.permall")
MAGIC = "Unsplit desktop VM v1"


class Store:
    def __init__(self, root):
        self.root = Path(root).absolute()
        require(self.root.resolve() == self.root, "use a direct, local workspace path")

    @contextlib.contextmanager
    def locked(self, create=False):
        if create:
            self.root.mkdir(mode=0o700)
            flush_dir(self.root.parent)
        st = self.root.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid()
                and not st.st_mode & 0o077, "private workspace required")
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(os.path.samestat(st, os.fstat(fd)), "workspace changed")
            if create:
                durable_write(self.root / "LAB", pack([MAGIC, secrets.token_hex(16)]))
                flush_dir(self.root)
            magic, self.owner = unpack(self.root / "LAB")
            require(magic == MAGIC and re.fullmatch("[0-9a-f]{32}", self.owner), "not a lab")
            yield self
        finally:
            os.close(fd)

    def folder(self, name):
        require(isinstance(name, str) and re.fullmatch("vm-[0-9a-f]{32}", name),
                "invalid generation")
        path = self.root / name
        require(path.resolve(strict=True) == path and path.is_dir() and not path.is_symlink(),
                "unexpected generation location")
        return path

    def fingerprints(self, path, sync=False):
        folder = path / "tpm"
        require(folder.resolve(strict=True) == folder and folder.is_dir(), "unsafe TPM state")
        result = {name: digest(path / name, sync=sync) for name in BASE}
        if sync:
            flush_dir(folder)
            flush_dir(path)
        return result

    def verify(self, name):
        path = self.folder(name)
        record = unpack(path / "RECEIPT")
        require(record["owner"] == self.owner and record["id"] == name and
                record["mode"] in ("ubuntu", "dual", "windows") and
                record["files"] == self.fingerprints(path), "damaged VM generation")
        return record

    def current(self):
        head = unpack(self.root / "ACTIVE")
        require(head["owner"] == self.owner, "foreign VM pointer")
        return self.verify(head["active"])

    def new(self, prior=None):
        folder = self.root / ("vm-" + secrets.token_hex(16))
        folder.mkdir(mode=0o700)
        (folder / "tpm").mkdir()
        if prior:
            original = self.folder(prior["id"])
            for item in BASE:
                clone(original / item, folder / item)
            require(self.fingerprints(folder) == prior["files"], "incomplete VM copy")
        return folder

    def publish(self, folder, mode, prior=None, *, history=(), samples=None):
        require(mode in ("ubuntu", "dual", "windows"), "unknown generation mode")
        require(self.folder(folder.name) == folder, "wrong generation")
        record = dict(owner=self.owner, id=folder.name, mode=mode, history=list(history),
                      samples=samples or {}, files=self.fingerprints(folder, True),
                      previous=prior["id"] if prior else None)
        durable_write(folder / "RECEIPT", pack(record))
        flush_dir(folder)
        flush_dir(self.root)
        self.activate(folder.name)

    def activate(self, name):
        pending = self.root / "PENDING"
        durable_write(pending, pack(dict(owner=self.owner, active=name)))
        os.replace(pending, self.root / "ACTIVE")
        flush_dir(self.root)

    def recover(self, rollback=False):
        # No automatic promotion of a partially written or unverified copy.
        current = self.current()
        pending = self.root / "PENDING"
        if os.path.lexists(pending):
            regular(pending)
            pending.rename(self.root / ("aborted-" + secrets.token_hex(16)))
            flush_dir(self.root)
        if rollback:
            require(current["previous"], "no retained predecessor")
            current = self.verify(current["previous"])
            self.activate(current["id"])
        return current
