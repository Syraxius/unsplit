import copy
from pathlib import Path
import tempfile
import unittest

from manager.plan import DATA, ESP, GIB, LINUX, MIB, MSR, RECOVERY, SCHEMA, boot_payload_bytes, load, plan
from manager.reclaim import create_layout, relocated


def pair():
    parts = []
    pos = MIB
    for kind, size in ((ESP, 260 * MIB), (MSR, 16 * MIB), (DATA, 681 * GIB),
                       (RECOVERY, 1100 * MIB), (LINUX, 244 * GIB),
                       (DATA, 26 * GIB), (RECOVERY, 260 * MIB)):
        parts.append(dict(type=kind, size=size, start=pos))
        pos += size
    common = dict(schema=SCHEMA, bytes=pos + MIB, partitions=parts)
    mint = dict(common, origin="linux", profile="mint-22.3-cinnamon", root=4, esp=0,
                efi_free=180*MIB, boot_payload_bytes=25*MIB, used=107*GIB, inodes=720000,
                hardware=dict(secure_boot="off", tpm_major="2"))
    win = dict(copy.deepcopy(common), origin="windows", os=2, free=200*GIB,
               filesystem="NTFS", healthy=True, hibernation_disabled=True,
               encryption="decrypted", secure_boot=False)
    return mint, win


class Planning(unittest.TestCase):
    def test_kernel_and_initramfs_measurement(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            kernel, initrd = directory / "vmlinuz-test", directory / "initrd.img-test"
            kernel.write_bytes(b"kernel")
            self.assertIsNone(boot_payload_bytes(directory, "test"))
            initrd.symlink_to(kernel)
            self.assertIsNone(boot_payload_bytes(directory, "test"))
            initrd.unlink()
            initrd.write_bytes(b"initrd")
            self.assertEqual(boot_payload_bytes(directory, "test"), 12)

    def test_full_size_boot_images_overflow_small_esp(self):
        mint, win = pair()
        mint.update(efi_free=180 * MIB, boot_payload_bytes=189 * MIB)
        decision = plan(mint, win)
        self.assertEqual(decision["single_payload_shortfall_bytes"], 9 * MIB)
        self.assertEqual(decision["efi_shortfall_bytes"], (3 * 189 + 66 - 180) * MIB)
        self.assertIn("insufficient_efi_space", decision["blockers"])
        self.assertFalse(decision["firmware_changes"])
        del mint["boot_payload_bytes"]
        decision = plan(mint, win)
        self.assertIsNone(decision["efi_shortfall_bytes"])
        self.assertIn("boot_payload_size_unknown", decision["blockers"])
        with self.assertRaises(ValueError):
            plan(dict(mint, boot_payload_bytes=False), win)

    def test_recovery_between_windows_and_linux(self):
        mint, win = pair()
        report = plan(mint, win)
        self.assertEqual(report["reclaim"], "requires_verified_winre_relocation")
        self.assertEqual(len(report["preserve_partition_offsets"]), 5)
        self.assertFalse(report["live_writes"])
        self.assertFalse(report["blockers"])
        self.assertEqual(report["efi_shortfall_bytes"], 0)

    def test_missing_and_uncertain_windows(self):
        mint, win = pair()
        self.assertIsNone(plan(mint)["windows_shortfall_bytes"])
        self.assertIn("windows_report_required", plan(mint)["blockers"])
        for field, value in (("encryption", "unknown"), ("encryption", "protected"),
                             ("hibernation_disabled", None), ("healthy", False),
                             ("filesystem", "FAT32"), ("free", 0)):
            self.assertTrue(plan(mint, {**win, field: value})["blockers"])

    def test_preserve_firmware_and_original(self):
        mint, win = pair()
        mint["hardware"]["setup_mode"] = "on"
        r = plan(mint, win)
        self.assertEqual(r["blockers"], [])
        self.assertFalse(r["firmware_changes"] or r["reclaim_authorized"])
        win.update(encryption="protected", secure_boot=True)
        mint["hardware"]["secure_boot"] = "on"
        self.assertIn("secure_boot_and_tpm_required", plan(mint, win)["blockers"])
        mint["hardware"]["setup_mode"] = "off"
        self.assertEqual(plan(mint, win)["blockers"], ["physical_unlock_not_qualified"])
        for record in (mint, win):
            record["partitions"][3]["size"] -= MIB
        self.assertEqual(plan(mint, win)["reclaim"], "blocked")

    def test_recovery_location_cannot_authorize_reclaim(self):
        mint, win = pair()
        self.assertEqual(plan(mint, win)["winre_location"], "unknown")
        win["winre_location_offset"] = win["partitions"][3]["start"]
        self.assertEqual(plan(mint, win)["winre_location"], "matches_unverified")
        self.assertFalse(plan(mint, win)["reclaim_authorized"])
        win["winre_location_offset"] = win["partitions"][6]["start"]
        self.assertEqual(plan(mint, win)["reclaim"], "blocked")

    def test_measurements(self):
        mint, win = pair()
        expected = plan(mint, win)["staging_estimate_bytes"]
        win["free"] = expected - 1
        mint["efi_free"] = MIB
        report = plan(mint, win)
        self.assertEqual(report["windows_shortfall_bytes"], 1)
        self.assertEqual(report["additional_gib_to_free_on_windows"], 1)
        self.assertGreater(report["efi_shortfall_bytes"], 0)
        self.assertEqual(len(report["blockers"]), 2)

    def test_reject_drift_and_overlaps(self):
        mint, win = pair()
        win["partitions"][0]["size"] -= MIB
        with self.assertRaises(ValueError):
            plan(mint, win)
        mint["partitions"][4]["start"] -= MIB
        with self.assertRaises(ValueError):
            plan(mint)
        for field, bad in (("used", False), ("used", -1), ("root", 1000), ("profile", None)):
            mint, win = pair()
            mint[field] = bad
            if field == "profile":
                self.assertIn("unsupported_linux_profile", plan(mint, win)["blockers"])
            else:
                with self.assertRaises(ValueError):
                    plan(mint, win)

    def test_refuse_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "report.json"
            path.write_text('{"free":0,"free":100}')
            with self.assertRaises(ValueError):
                load(path)

    def test_seven_partition_transform(self):
        before = create_layout()
        after = relocated(before)
        for number in (1, 2, 6, 7):
            self.assertEqual(before[number], after[number])
        self.assertNotIn(5, after)
        self.assertEqual(after[4][0] + after[4][1], before[6][0])
        self.assertEqual(after[3][1], before[3][1] + before[5][1])
        before[4] = before[6]
        with self.assertRaises(ValueError):
            relocated(before)

    def test_preserve_explicit_gap_before_oem(self):
        before = create_layout(tail_gap_mib=1050)
        with self.assertRaises(ValueError):
            relocated(before)
        with self.assertRaises(ValueError):
            relocated(before, tail_gap_mib=1051)
        after = relocated(before, tail_gap_mib=1050)
        self.assertEqual(after[4][0] + after[4][1], before[5][0] + before[5][1])
        self.assertEqual(after[6][0] - after[4][0] - after[4][1], 1050 * 2048)
        self.assertEqual(after[3][1] - before[3][1], before[5][1])
        for i in (1, 2, 6, 7):
            self.assertEqual(before[i], after[i])
        for i in (4, 5, 6, 7):
            moved = dict(before)
            moved[i] = (moved[i][0] + 1, *moved[i][1:])
            with self.assertRaises(ValueError):
                relocated(moved, tail_gap_mib=1050)
        for bad in (True, -1, 1.0, 2049):
            with self.assertRaises(ValueError):
                create_layout(tail_gap_mib=bad)
            with self.assertRaises(ValueError):
                relocated(before, tail_gap_mib=bad)
