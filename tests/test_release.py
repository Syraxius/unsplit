from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import release


class Release(unittest.TestCase):
    def test_only_reviewed_captures_are_allowed(self):
        for name in ("docs/boot-menu.png", "docs/windows-preview.png", "docs/unsplit-iso.png", "docs/unified-storage.png"):
            data = release.checked_source(release.ROOT, name)
            with tempfile.TemporaryDirectory() as work:
                root = Path(work).resolve()
                (root / "docs").mkdir()
                (root / name).write_bytes(data + b"modified")
                with self.assertRaises(ValueError):
                    release.checked_source(root, name)

    def test_binary_private_and_recovery_material(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            for content in (b"text\x00binary", b"-----BEGIN " + b"PRIVATE " + b"KEY-----",
                            b"-".join([b"123456"] * 8), b"ghp_" + b"a" * 36):
                (root / "test").write_bytes(content)
                with self.assertRaises(ValueError):
                    release.checked_source(root, "test")

    def test_manifest(self):
        files = release.manifest()
        self.assertIn("LICENSE", files)
        self.assertIn("research/bitlocker/tpm-boot", files)
        self.assertNotIn("dist", files)
        for value in ("one one", "../out", "/abs", "a/../b", "a//b", "a\\b"):
            with patch.object(release, "FILES", {"": value}), self.assertRaises(ValueError):
                release.manifest()

    def test_public_documents_are_complete_in_archive(self):
        paths = set(release.manifest())
        for name in paths:
            path = release.ROOT / name
            self.assertTrue(path.is_file(), name)
            if not name.endswith(".md"):
                continue
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text()):
                target = link.split("#")[0]
                if not target or "://" in target:
                    continue
                relative = (path.parent / target).resolve().relative_to(release.ROOT)
                self.assertIn(relative.as_posix(), paths, f"{name} links to {link}")

    def test_refuse_replacing_an_existing_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / ("unsplit-" + release.VERSION + ".zip")
            for target in (path, Path(str(path) + ".sha256")):
                target.write_text("previous build")
                with self.assertRaises(FileExistsError):
                    release.build(folder)
                self.assertEqual(target.read_text(), "previous build")
                target.unlink()

    def test_link_refusal(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            (root / "b").write_bytes(b"hello")
            (root / "a").symlink_to("b")
            with self.assertRaises(ValueError):
                release.checked_source(root, "a")
