"""Regression tests using the recorded OS measurements. No VM or media required."""
import contextlib
import io
from pathlib import Path
import re
import unittest

from native.verify import check_ntfs, check_refusal, verify


class HandoffTests(unittest.TestCase):
    def setUp(self):
        transcript = Path(__file__).with_name("native").joinpath("results.txt").read_text()
        parts = re.split(r"^=== ([\w-]+) ===\n", transcript, flags=re.M)
        self.logs = dict(zip(parts[1::2], parts[2::2]))

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()):
            verify({n: self.logs[f"W{n}"] for n in range(1, 5)},
                   {n: self.logs[f"L{n}"] for n in range(2, 5)},
                   self.logs["pressure"], self.logs["release"])

    def test_run(self):
        self.check()

    def test_filesystem_checks(self):
        for stage in ("prepare", "check-volume"):
            check_ntfs(self.logs[stage], stage)
            with self.assertRaises(ValueError):
                check_ntfs(self.logs["baseline"] + f"\nDONE {stage}\n", stage)
        check_refusal(self.logs["refusal"])
        with self.assertRaises(ValueError):
            check_refusal(self.logs["L4"])

    def test_reject_incomplete_or_inconsistent_runs(self):
        cases = [
            ("W1", "explorer.exe", "cmd.exe"),
            ("W2", "LINUX-2", "LINUX-1"),
            ("W3", r"image_bytes=\d+", "image_bytes=900000000"),
            ("L2", r"target_KiB=\d+", "target_KiB=0"),
            ("L3", "/payload: OK", "/payload: FAILED"),
            ("pressure", "oversize error=112", "oversize error=5"),
            ("L4", r"start ntfs_KiB=\d+ ext4_KiB=\d+", "start ntfs_KiB=999999 ext4_KiB=1"),
            ("L4", r"full ntfs_KiB=\d+", "full ntfs_KiB=0"),
            ("L4", r"recovered ntfs_KiB=\d+", "recovered ntfs_KiB=1"),
            ("release", "DONE release", "error"),
            ("W4", "PASS WINDOWS 4", "FAIL"),
        ]
        for stage, pattern, replacement in cases:
            with self.subTest(stage=stage, pattern=pattern):
                original = self.logs[stage]
                self.logs[stage] = re.sub(pattern, replacement, original)
                self.assertNotEqual(original, self.logs[stage])
                with self.assertRaises(ValueError):
                    self.check()
                self.logs[stage] = original


if __name__ == "__main__":
    unittest.main()
