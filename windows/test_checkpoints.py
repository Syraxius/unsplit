"""Storage fault tests on tiny files. No VM, privileges or OS images."""
import errno
import fcntl
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from checkpoints import CHUNK, Store, digest, pack
import unsplit


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "machine"
        self.manager = Store(self.root).locked(create=True)
        self.store = self.manager.__enter__()
        self.addCleanup(self.manager.__exit__, None, None, None)
        (self.root / "maintenance.raw").write_bytes(b"media")
        first = self.store.new()
        self.disk = first / "disk.raw"
        with self.disk.open("xb") as out:
            out.seek(CHUNK - 2)
            out.write(b"edge")
            out.seek(3 * CHUNK + 87)
            out.write(b"tail")
        (first / "fallback.efi").write_bytes(b"Windows")
        (first / "tpm").mkdir()
        (first / "tpm/tpm2-00.permall").write_bytes(b"TPM")
        self.store.commit(first, "dual", "a" * 64)
        self.start = self.store.current()

    def next(self):
        return self.store.fork(self.start["active"])

    def save(self, folder):
        self.store.commit(folder, "windows", "a" * 64, self.start)

    def test_interrupted_owner_creation(self):
        owner = self.store.owner
        path = self.root / (".creating-" + owner + "-gen-" + "c" * 32)
        for prefix in (None, "", owner[:9], owner):
            path.mkdir(mode=0o700)
            if prefix is not None:
                (path / "OWNER").write_text(prefix)
            self.store.discard(self.start)
            self.assertFalse(path.exists())
            self.assertEqual(self.store.current(), self.start)

    def test_refuse_foreign_staging_contents(self):
        path = self.root / (".creating-" + self.store.owner + "-gen-" + "e" * 32)
        path.mkdir(mode=0o700)
        marker = path / "OWNER"
        marker.write_text("foreign")
        with self.assertRaises(ValueError):
            self.store.discard(self.start)
        self.assertEqual(marker.read_text(), "foreign")
        marker.unlink()
        marker.symlink_to(self.disk)
        with self.assertRaises(ValueError):
            self.store.discard(self.start)
        self.assertTrue(marker.is_symlink())
        marker.unlink()
        (path / "notes").write_text("keep")
        with self.assertRaises(ValueError):
            self.store.discard(self.start)
        self.assertEqual((path / "notes").read_text(), "keep")

    def test_exclusive_creation_and_lock(self):
        with self.assertRaises(FileExistsError), Store(self.root).locked(create=True):
            self.fail("accepted an existing directory")
        with self.assertRaises(BlockingIOError), Store(self.root).locked():
            self.fail("allowed a concurrent operation")

    def test_install_failure_and_destination_race(self):
        target = self.root.parent / "destination"
        with patch("unsplit.install", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                unsplit.install_new(target, None)
        self.assertFalse(target.exists())
        with patch("unsplit.install", side_effect=lambda *_: target.mkdir()), \
                patch("unsplit.status"):
            with self.assertRaises(FileExistsError):
                unsplit.install_new(target, None)
        self.assertEqual([], list(target.iterdir()))

    def test_publish_new_workspace(self):
        target = self.root.parent / "destination"
        lab, vm = Mock(), Mock()

        def prepare(_, *, persistent):
            self.assertTrue(persistent)
            Path("maintenance/sources").mkdir(parents=True)
            Path("maintenance/usb.raw").write_bytes(b"test")
            Path("signing.key").write_bytes(b"temporary")

        def deploy():
            Path("disk.raw").write_bytes(b"guest")
            Path("fallback.efi").write_bytes(b"UEFI")
            Path("tpm").mkdir()
            Path("tpm/tpm2-00.permall").write_bytes(b"state")

        def maintenance(stick):
            self.assertEqual(stick.read_bytes(), b"test")
            Path("maintenance").mkdir()

        lab.prepare.side_effect = prepare
        lab.deploy.side_effect = deploy
        vm.add_linux.return_value = "a" * 64
        vm.maintenance.side_effect = maintenance
        with patch.dict("sys.modules", native_lab=lab, managed_vm=vm), patch("builtins.print"):
            unsplit.install_new(target, None)
        vm.windows.assert_called_once_with(first=True)
        vm.maintenance.assert_called_once()
        self.assertFalse(list(target.rglob("signing.key")))
        with Store(target).locked() as machine:
            machine.verify(machine.current()["active"])

    def test_interrupted_clone_and_recovery(self):
        with patch.object(fcntl, "ioctl", side_effect=OSError(errno.EOPNOTSUPP, "no reflink")), \
                patch("checkpoints.os.pwrite", side_effect=OSError(errno.ENOSPC, "full")):
            with self.assertRaises(OSError):
                self.next()
        self.store.recover()
        self.assertEqual(self.start, self.store.current())
        self.assertEqual([], self.store.garbage(self.start))

    def test_incomplete_owner_write(self):
        with patch("checkpoints.os.fsync", side_effect=OSError(errno.ENOSPC, "full")):
            with self.assertRaises(OSError):
                self.store.new()
        self.assertEqual([], self.store.garbage(self.start))
        self.store.recover()

    def test_commit_cannot_reuse_selected_or_previous_directory(self):
        original = self.store.root / self.start["active"]["id"]
        with self.assertRaises(ValueError):
            self.save(original)
        self.save(self.next())
        current = self.store.current()
        with self.assertRaises(ValueError):
            self.store.commit(original, "dual", "a" * 64, current)
        self.assertEqual(current, self.store.current())

    def test_sparse_digest(self):
        path = self.root / "dense"
        path.write_bytes(self.disk.read_bytes())
        self.assertEqual(digest(self.disk), digest(path))
        with path.open("r+b") as f:
            f.seek(CHUNK * 2)
            f.write(b"x")
        self.assertNotEqual(digest(self.disk), digest(path))

    def test_bad_media_and_tpm_refused(self):
        for path in [self.root / "maintenance.raw", self.disk.parent / "tpm/tpm2-00.permall",
                     self.disk.parent / "fallback.efi", self.disk]:
            with self.subTest(path=path):
                data = path.read_bytes()
                path.write_bytes(data + b"x")
                with self.assertRaises(ValueError):
                    self.next()
                path.write_bytes(data)

    def test_uncommitted_disk_never_becomes_active(self):
        stage = self.next()
        (stage / "disk.raw").write_bytes(b"modified")
        with patch("checkpoints.os.replace", side_effect=OSError("power loss")):
            with self.assertRaises(OSError):
                self.save(stage)
        self.assertTrue((self.root / "NEXT").exists())
        self.store.recover()
        self.assertEqual(self.store.current(), self.start)
        self.assertFalse(stage.exists())
        self.assertFalse((self.root / "NEXT").exists())

    def test_cut_after_pointer_swap(self):
        stage = self.next()
        change = os.replace

        def interrupt(src, dst):
            change(src, dst)
            raise OSError("interrupted before directory sync")

        with patch("checkpoints.os.replace", side_effect=interrupt):
            with self.assertRaises(OSError):
                self.save(stage)
        self.store.recover()
        self.assertEqual(self.store.current()["active"]["id"], stage.name)
        self.assertEqual(self.store.current()["previous"], self.start["active"])

    def test_rollback_and_retention(self):
        stage = self.next()
        self.save(stage)
        self.store.rollback()
        state = self.store.current()
        self.assertEqual(state["active"], self.start["active"])
        self.assertEqual(state["serial"], 3)
        self.assertEqual(state["previous"]["id"], stage.name)
        doomed = self.store.fork(state["active"])
        self.store.commit(doomed, "dual", "a" * 64, state)
        self.store.discard(self.store.current())
        self.assertFalse(stage.exists())
        self.assertTrue(self.disk.exists())
        self.assertTrue(doomed.exists())

    def test_bad_current_can_rollback(self):
        stage = self.next()
        self.save(stage)
        (stage / "disk.raw").write_bytes(b"corrupted")
        with self.assertRaises(ValueError):
            self.store.recover()
        self.store.rollback()
        self.store.recover()
        self.assertEqual(self.store.current()["active"], self.start["active"])

    def test_bad_pointer_does_not_guess(self):
        stage = self.next()
        self.store.pointer.write_bytes(b'{"record":')
        with self.assertRaises(ValueError):
            self.store.recover()
        self.assertTrue(self.disk.exists())
        self.assertTrue(stage.exists())

    def test_path_escape_and_links(self):
        stage = self.next()
        (stage / "disk.raw").unlink()
        (stage / "disk.raw").symlink_to(self.disk)
        with self.assertRaises(ValueError):
            self.save(stage)
        self.store.recover()
        self.assertTrue(self.disk.exists())
        self.start["active"]["id"] = "../../outside"
        self.store.pointer.write_bytes(pack(self.start))
        with self.assertRaises(ValueError):
            self.store.current()

    def test_failed_flush_no_publish(self):
        stage = self.next()
        with patch("checkpoints.os.fsync", side_effect=OSError(errno.EIO, "failed flush")):
            with self.assertRaises(OSError):
                self.save(stage)
        self.assertEqual(self.store.current(), self.start)

    def test_stale_commit_rejected(self):
        a = self.next()
        b = self.next()
        self.save(a)
        with self.assertRaises(ValueError):
            self.save(b)
        self.assertEqual(self.store.current()["active"]["id"], a.name)


if __name__ == "__main__":
    unittest.main()
