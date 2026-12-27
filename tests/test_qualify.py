import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from qualification import qualify as kit


class Kit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.job = self.parent / "machine"
        kit.run("prepare", self.job)
        # Real CLI smoke exercises the full payload. Keep unit tests small.
        size = patch.object(kit, "SIZE", 65536)
        size.start()
        self.addCleanup(size.stop)

    def test_round_trip(self):
        kit.run("test", self.job)
        evidence = kit.run("report", self.job)
        self.assertEqual(evidence["integrity"], "passed")
        self.assertEqual(evidence["production_qualification"], "untested")
        with self.assertRaises(ValueError):
            kit.run("cleanup", self.job)
        kit.run("cleanup", self.job, True)
        self.assertFalse(self.job.exists())

    def test_report_kernel_change_without_publishing_a_session_identifier(self):
        tag = "a" * 64
        with patch.object(kit, "session_tag", return_value=tag):
            kit.run("test", self.job)
            out = kit.run("report", self.job)
            self.assertEqual(out["kernel_session"], "same")
            self.assertNotIn(tag, json.dumps(out))
        with patch.object(kit, "session_tag", return_value="b" * 64):
            self.assertEqual(kit.run("report", self.job)["kernel_session"], "changed")
        with patch.object(kit, "session_tag", return_value=None):
            self.assertEqual(kit.run("report", self.job)["kernel_session"], "unknown")

    def test_session_salt_and_format(self):
        source = self.parent / "boot_id"
        self.assertIsNone(kit.session_tag("a", source))
        source.write_text("bad input")
        self.assertIsNone(kit.session_tag("a", source))
        source.write_text("11111111-1111-1111-1111-111111111111\n")
        self.assertNotEqual(kit.session_tag("a", source), kit.session_tag("b", source))

    def test_interrupted_commit(self):
        kit.run("test", self.job)
        for before_rename in (True, False):
            if before_rename:
                (self.job / "sample").rename(self.job / "pending")
            (self.job / "digest").rename(self.job / "pending.digest")
            kit.run("recover", self.job)
            kit.run("report", self.job)

    def test_torn_payload(self):
        (self.job / "pending").write_bytes(b"incomplete")
        self.assertEqual(kit.run("recover", self.job)["status"], "no committed sample")
        kit.run("test", self.job)
        (self.job / "sample").write_bytes(b"damaged")
        for action in ("recover", "report"):
            with self.assertRaises(ValueError):
                kit.run(action, self.job)

    def test_reject_aliases_and_extra_files(self):
        outside = self.parent / "personal"
        outside.write_bytes(b"retain")
        for create in (lambda p: p.symlink_to(outside), lambda p: os.link(outside, p),
                       lambda p: (self.job / "notes").touch()):
            target = self.job / "sample"
            create(target)
            with self.assertRaises(ValueError):
                kit.run("cleanup", self.job, True)
            target.unlink(missing_ok=True)
            self.assertEqual(outside.read_bytes(), b"retain")

    def test_refuse_unowned_or_locked(self):
        with self.assertRaises(FileExistsError):
            kit.run("prepare", self.job)
        with kit.locked(self.job), self.assertRaises(BlockingIOError):
            kit.run("test", self.job)
        with self.assertRaises(ValueError):
            kit.run("cleanup", self.parent, True)

    def test_refuse_traversal_or_folder_alias(self):
        alias = self.parent / "linked"
        alias.symlink_to(self.job, target_is_directory=True)
        for path in [alias, alias / ".." / "machine"]:
            with self.assertRaises(ValueError):
                kit.run("cleanup", path, True)
            self.assertTrue((self.job / "format").is_file())

    def test_refuse_unrelated_digest_and_sample(self):
        kit.run("test", self.job)
        (self.job / "digest").write_text("0" * 64)
        for action in ("recover", "report"):
            with self.assertRaises(ValueError):
                kit.run(action, self.job)

    def test_inventory_never_exports_raw_identifiers(self):
        path = self.parent / "sys/class/dmi/id"
        path.mkdir(parents=True)
        (path / "product_name").write_text("GU604VI owner-123")
        (path / "sys_vendor").write_text("ASUS owner-123")
        (path / "product_serial").write_text("private-456")
        out = kit.inventory(self.parent)
        self.assertEqual(out["model"], "ASUS GU604VI")
        self.assertNotRegex(json.dumps(out), "owner-123|private-456")

    def test_low_space_stops_before_write(self):
        with patch.object(kit.shutil, "disk_usage") as usage:
            usage.return_value.free = 65536
            with self.assertRaises(ValueError):
                kit.run("test", self.job)
        self.assertEqual(list(self.job.iterdir()), [self.job / "format"])
