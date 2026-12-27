from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from manager.store import BASE, Store


class Generations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Store(Path(tmp.name).resolve() / "lab")
        with self.lab.locked(create=True) as db:
            folder = db.new()
            for item in BASE:
                (folder / item).write_text(item)
            db.publish(folder, "ubuntu")
            self.previous = db.current()

    def test_copy_commit_and_rollback(self):
        with self.lab.locked() as db:
            next_vm = db.new(self.previous)
            (next_vm / "disk.raw").write_text("second")
            db.publish(next_vm, "dual", self.previous)
            self.assertEqual(db.current()["mode"], "dual")
            self.assertEqual(db.recover(rollback=True), self.previous)
            self.assertTrue(next_vm.exists())

    def test_exit_before_pointer_change(self):
        with self.lab.locked() as db:
            next_vm = db.new(self.previous)
            with patch("manager.store.os.replace", side_effect=OSError), self.assertRaises(OSError):
                db.publish(next_vm, "dual", self.previous)
            self.assertEqual(db.recover(), self.previous)
            self.assertFalse((db.root / "PENDING").exists())
            self.assertTrue(next_vm.exists())

    def test_firmware_and_tpm_corruption(self):
        with self.lab.locked() as db:
            folder = db.folder(self.previous["id"])
            for item in BASE:
                path = folder / item
                path.write_text("torn")
                with self.assertRaises(ValueError):
                    db.recover()
                path.write_text(item)

    def test_foreign_paths_and_lock(self):
        with self.lab.locked() as db:
            with self.assertRaises(BlockingIOError), self.lab.locked():
                pass
            with self.assertRaises(ValueError):
                db.folder("../foo")
            (db.root / "ACTIVE").unlink()
            (db.root / "ACTIVE").symlink_to(db.root / "LAB")
            with self.assertRaises(ValueError):
                db.recover()
