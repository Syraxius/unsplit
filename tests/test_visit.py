import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from diagnostic.visit import launcher
from manager.plan import disk_digest, load, MIB
from manager.visit import assessment, verify_visit
from test_plan import pair

TAG = hashlib.sha256(bytes(32)).hexdigest()
DISK = {"ptuuid": "aaaaaaaa-dead-beef-0000-000000000001"}
IDS = [{"partuuid": f"12345678-1234-1234-1234-{n:012d}"} for n in range(7)]


def reports():
    mint, win = pair()
    mint["hardware"]["setup_mode"] = "on"
    mint.update(boot_payload_bytes=189*MIB, disk_sha256=disk_digest(TAG, DISK, IDS))
    win.update(disk_sha256=mint["disk_sha256"], captured_utc=1000, dirty=False)
    return mint, win


class Visit(unittest.TestCase):
    def test_removable_boot_only(self):
        mint, win = reports()
        result = assessment(mint, win, 1100)
        self.assertFalse(result["blockers"])
        self.assertEqual(result["installed_plan"]["blockers"], ["insufficient_efi_space"])
        self.assertTrue(result["remaining_checks"])
        self.assertFalse(any(result[k] for k in ("live_writes", "firmware_changes",
                                                 "migration_authorized", "reclaim_authorized")))

    def test_unknown_states_and_shortfalls(self):
        mint, win = reports()
        for field, value, reason in [
            ("dirty", None, "clean_ntfs_unconfirmed"), ("dirty", 0, "clean_ntfs_unconfirmed"),
            ("dirty", True, "clean_ntfs_unconfirmed"), ("free", 5, "insufficient_windows_space"),
            ("secure_boot", None, "firmware_state_changed_or_unknown"),
            ("hibernation_disabled", False, "full_shutdown_required"),
            ("encryption", "protected", "physical_unlock_not_qualified"),
            ("encryption", "unknown", "encryption_unknown_or_transitioning")]:
            with self.subTest(field=field, value=value):
                result = assessment(mint, dict(win, **{field: value}), 1100)
                self.assertIn(reason, result["blockers"])
                if field == "free":
                    self.assertGreater(result["installed_plan"]["additional_gib_to_free_on_windows"], 0)

    def test_wrong_time_and_disk(self):
        mint, win = reports()
        for t in (600, 87401):
            with self.assertRaises(ValueError):
                assessment(mint, win, t)
        for tag, ids in [(TAG, IDS[::-1]), ("a"*64, IDS)]:
            with self.assertRaises(ValueError):
                assessment(mint, dict(win, disk_sha256=disk_digest(tag, DISK, ids)), 1100)
        for ids in (IDS + IDS, [{"partuuid": None}], [{"partuuid": "0"*32}]):
            with self.assertRaises(ValueError):
                disk_digest(TAG, DISK, ids)

    def test_refuse_unmounted_directory(self):
        with tempfile.TemporaryDirectory() as temp, self.assertRaisesRegex(ValueError, "read-only"):
            verify_visit(Path(temp), {})

    def test_verify_bound_visit(self):
        mint, win = reports()
        def sha(data):
            return hashlib.sha256(data).hexdigest()
        ref = dict(pair_sha256=TAG, loader_sha256=sha(b"efi"), launcher_sha256=sha(b"cmd"),
                   desktop_sha256=sha(b"root"))
        win.update(pair_sha256=TAG, pool_sha256=sha(b"fixture"))
        with tempfile.TemporaryDirectory() as temp:
            usb = Path(temp).resolve()
            (usb / "EFI/BOOT").mkdir(parents=True)
            (usb / "EFI/BOOT/BOOTX64.EFI").write_bytes(b"efi")
            (usb / "CHECK07.cmd").write_bytes(b"cmd")
            folder = usb / "UNSPLIT6"
            folder.mkdir()
            (folder / "PAIR.ID").write_bytes(bytes(32))
            with (folder / "POOL.IMG").open("xb") as out:
                out.truncate(512*MIB)
            report = folder / "WINDOWS.JSON"
            report.write_text(json.dumps(win))
            with (patch("manager.visit.os.path.ismount", return_value=True),
                  patch("manager.visit.os.statvfs") as flags,
                  patch("manager.visit.time.time", return_value=1001),
                  patch("manager.visit.linux_report", return_value=mint),
                  patch("manager.visit.digest", side_effect=lambda p: sha(
                      b"fixture" if p.name == "POOL.IMG" else p.read_bytes())),
                  patch("manager.visit.verify_pool") as verify):
                flags.return_value.f_flag = 0
                with self.assertRaisesRegex(ValueError, "read-only"):
                    verify_visit(usb, ref)
                flags.return_value.f_flag = os.ST_RDONLY
                for field in ("pair_sha256", "pool_sha256", "disk_sha256"):
                    report.write_text(json.dumps(dict(win, **{field: "a"*64})))
                    with self.assertRaises(ValueError):
                        verify_visit(usb, ref)
                report.write_text(json.dumps(win))
                with self.assertRaisesRegex(ValueError, "changed diagnostic"):
                    verify_visit(usb, dict(ref, launcher_sha256=sha(b"changed")))
                verify.assert_not_called()
                result = verify_visit(usb, ref)
                self.assertTrue(result["pool_digest_matched"])
                self.assertFalse(result["migration_authorized"])
                verify.assert_called_once_with(folder / "POOL.IMG", bytes(32), ref["desktop_sha256"])

    def test_launch_format(self):
        cmd = launcher(TAG)
        self.assertTrue(cmd.isascii())
        self.assertIn(b"\r\n", cmd)
        self.assertNotIn(b"\n", cmd.replace(b"\r\n", b""))
        self.assertLess(max(map(len, cmd.splitlines())), 7801)
        self.assertIn(b"CreateNew", cmd)
        for text in (b"executionpolicy", b"invoke-expression", b"powercfg", b"set-itemproperty"):
            self.assertNotIn(text, cmd.lower())
        with self.assertRaises(ValueError):
            launcher("a"*62+"%1")

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("pwsh"), "Linux PowerShell fixtures")
    def test_collector(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            def run(mode, success=True):
                child = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File",
                                        Path(__file__).with_name("visit.ps1").resolve(), mode],
                                       cwd=folder, capture_output=True, text=True, timeout=30)
                self.assertEqual(child.returncode == 0, success, child.stdout + child.stderr)
                if success:
                    self.assertIn("Report verified", child.stdout)
                return child
            mint, _ = reports()
            entries = [dict(PartitionNumber=i+1, Offset=p["start"], Size=p["size"],
                            GptType=p["type"], Guid=IDS[i]["partuuid"])
                       for i, p in enumerate(mint["partitions"])]
            mint["bytes"] = 2**40
            (folder / "layout.json").write_text(json.dumps(entries))
            (folder / "CHECK07.cmd").write_bytes(launcher(TAG))
            token = folder / r"U:\UNSPLIT6\PAIR.ID"
            dest = folder / r"U:\UNSPLIT6\WINDOWS.JSON"
            pool = folder / r"U:\UNSPLIT6\POOL.IMG"
            with pool.open("xb") as out:
                out.truncate(512*MIB)
            token.write_bytes(b"x"*32)
            for mode in ("wrong_bus", "system", "wrong_pair"):
                run(mode, False)
                self.assertFalse(dest.exists())
            token.write_bytes(bytes(32))
            for mode in ("normal", "missing", "dirty", "hibernating", "fallback"):
                run(mode)
                report = load(dest)
                self.assertNotIn(DISK["ptuuid"], dest.read_text().lower())
                self.assertNotIn(IDS[0]["partuuid"], dest.read_text().lower())
                self.assertEqual(report["encryption"], "decrypted")
                self.assertEqual(report["pair_sha256"], TAG)
                self.assertEqual(report["disk_sha256"], mint["disk_sha256"])
                self.assertEqual(report["partitions"], mint["partitions"])
                self.assertIs(report["dirty"], None if mode == "missing" else mode == "dirty")
                issues = assessment(mint, report, report["captured_utc"])["blockers"]
                self.assertEqual(bool(issues), mode in ("missing", "dirty", "hibernating"))
                if mode == "normal":
                    run("again", False)
                    self.assertEqual(load(dest), report)
                dest.unlink()
