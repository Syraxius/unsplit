"""Private trial regression tests. No physical target or device is required."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from diagnostic.trial import launcher
from test_visit import IDS, TAG, reports


class Trial08(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rsync"), "requires rsync")
    def test_copy_and_dry_run_detect_subsecond_mtime(self):
        script = (Path(__file__).resolve().parents[1] / "diagnostic/trial-init").read_text()
        copy, verify = [s.split("/src/")[0].split()[1:] for s in script.splitlines()
                        if s.strip().startswith("/bin/rsync ")]
        self.assertIn("-aHAXxnc", verify)
        with tempfile.TemporaryDirectory() as temp:
            src, dst = Path(temp) / "src", Path(temp) / "dst"
            stamp = 1713134710123456789
            for tree, time in ((src, stamp), (dst, stamp + 12345)):
                tree.mkdir()
                (tree / "link").symlink_to("target")
                os.utime(tree / "link", ns=(time, time), follow_symlinks=False)
                os.utime(tree, ns=(time, time))
            paths = [str(src) + "/", str(dst) + "/"]
            self.assertTrue(subprocess.check_output(["rsync", *verify, *paths]))
            subprocess.run(["rsync", *copy, *paths], check=True, capture_output=True)
            self.assertEqual(dst.stat().st_mtime_ns, stamp)
            self.assertEqual((dst / "link").lstat().st_mtime_ns, stamp)
            self.assertEqual(subprocess.check_output(["rsync", *verify, *paths]), b"")

    def test_cmd(self):
        body = launcher(*("a" * 64 for i in range(4))).decode("ascii")
        self.assertLess(max(map(len, body.splitlines())), 7801)
        self.assertIn("if not errorlevel 2 exit /b 1", body)
        self.assertIn("if errorlevel 3 exit /b 1", body)
        self.assertNotIn("shutdown.exe", body.lower())
        for idx in range(4):
            fields = ["1" * 64] * 4
            fields[idx] = "0" * 62 + "%1"
            with self.assertRaises(ValueError):
                launcher(*fields)

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("pwsh"), "Linux PowerShell fixtures")
    def test_windows_guard(self):
        mint, win = reports()
        layout = [dict(PartitionNumber=i+1, Offset=p["start"], Size=p["size"],
                       GptType=p["type"], Guid=IDS[i]["partuuid"])
                  for i, p in enumerate(mint["partitions"])]
        token = "b" * 64
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "layout.json").write_text(json.dumps(layout))
            (folder / r"U:\UNSPLIT6\PAIR.ID").write_bytes(bytes(32))
            loader = folder / r"U:\EFI\BOOT\BOOTX64.EFI"
            (folder / "PREP08.cmd").write_bytes(
                launcher(TAG, win["disk_sha256"], token, hashlib.sha256(b"efi").hexdigest()))
            receipt = folder / r"U:\ARM08.TXT"
            called = folder / "power-called"
            for mode in ("loader", "disk", "dirty", "unknown", "partial", "space", "firmware",
                         "protected", "hibernate", "ok", "repeat"):
                with self.subTest(mode=mode):
                    called.unlink(missing_ok=True)
                    loader.write_bytes(b"other" if mode == "loader" else b"efi")
                    before = receipt.read_bytes() if receipt.exists() else None
                    child = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File",
                                            Path(__file__).with_name("trial08.ps1").resolve(), mode],
                                           cwd=folder, capture_output=True, text=True, timeout=30)
                    self.assertEqual(child.returncode == 0, mode == "ok", child.stdout + child.stderr)
                    self.assertEqual(called.exists(), mode in ("hibernate", "ok"), child.stderr)
                    if mode == "ok":
                        self.assertIn("READY 08", child.stdout)
                        self.assertRegex(receipt.read_text(), "^" + token + r" [0-9]{10}\Z")
                    else:
                        self.assertEqual(receipt.read_bytes() if receipt.exists() else None, before)
