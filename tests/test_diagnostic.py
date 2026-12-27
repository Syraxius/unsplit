import stat
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from diagnostic.build import initramfs, MODULES, CMDLINE, USB_MODULES, DESKTOP_MODULES
from diagnostic.cycles import journal_map, receipt
from diagnostic.persistence import alpine_result, check_ext4, result, system_result, shared_result
from diagnostic.verify import check_output, disk_stats, verify_capacity
from diagnostic.ram_check import check_space, driver, verify_file, MIB


class Diagnostic(unittest.TestCase):
    def unpack(self, image):
        files = {}
        pos = 0
        while pos < len(image):
            self.assertEqual(image[pos:pos+6], b"070701")
            fields = [int(image[p:p+8], 16) for p in range(pos+6, pos+110, 8)]
            pos += 110
            name = image[pos:pos+fields[11]-1].decode("ascii")
            pos = (pos + fields[11] + 3) & ~3
            data = image[pos:pos+fields[6]]
            pos = (pos + len(data) + 3) & ~3
            self.assertNotIn(name, files)
            files[name] = (fields[1], fields[9:11], data)
        return files

    def test_ramdisk_allowlist(self):
        files = self.unpack(initramfs(b"test-init", dict.fromkeys(MODULES, b"test-driver")))
        self.assertFalse(any(stat.S_ISBLK(entry[0]) for entry in files.values()))
        self.assertEqual(set(files), {"sys", "proc", "dev", "drivers", "init", "unsplit-probe",
                                     "dev/console", "dev/ttyS0", "TRAILER!!!"} |
                         {"drivers/" + n + ".ko" for n in ("hkdf", "nvme", "nvme-core", "vmd",
                                                            "nvme-keyring", "nvme-auth", "ntfs3")})
        self.assertEqual(files["dev/console"][1], [5, 1])
        self.assertEqual(files["dev/ttyS0"][1], [4, 64])
        self.assertEqual(files["init"][2], b"test-init")
        self.assertTrue({"noresume", "ro", "efi=noruntime"} <= set(CMDLINE.split()))
        self.assertFalse(any(x.startswith(("root=", "resume=")) for x in CMDLINE.split()))

    def test_storage_image_has_no_physical_disk_drivers(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            for name in ("blank.ntfs", "blank.ext4"):
                (path / name).write_bytes(name.encode())
            files = self.unpack(initramfs(b"test", dict.fromkeys(MODULES, b"driver"), path))
        self.assertEqual([name for name in files if name.endswith(".ko")], ["drivers/ntfs3.ko"])
        self.assertEqual({n: f[1] for n, f in files.items() if stat.S_ISBLK(f[0])},
                         {"dev/loop0": [7, 0], "dev/loop1": [7, 1]})
        self.assertEqual(files["blank.ext4"][2], b"blank.ext4")
        self.assertEqual(files["blank.ntfs"][2], b"blank.ntfs")

    def test_paired_usb_excludes_internal_drivers(self):
        tag = bytes(range(32))
        modules = dict.fromkeys({**USB_MODULES, **MODULES}, b"module")
        files = self.unpack(initramfs(b"init", modules, pair=tag))
        self.assertEqual({name for name in files if name.endswith(".ko")},
                         {"drivers/" + name + ".ko" for name in
                          ("ntfs3", "nls_iso8859-1", "usb-storage", "uas")})
        self.assertEqual(files["pair.id"][2], tag)
        self.assertNotIn("blank.ntfs", files)
        for params in (dict(pair=tag, cycle_lab=True), dict(pair=b"x")):
            with self.assertRaises(ValueError):
                initramfs(b"init", modules, **params)

    def test_desktop_keyboard_drivers_are_limited_to_paired_systems(self):
        tag, root = bytes(range(32)), b"h"*32
        modules = dict.fromkeys({**DESKTOP_MODULES, **MODULES}, b"module")
        files = self.unpack(initramfs(b"init", modules, pair=tag, system_hash=root, desktop=True))
        allowed = set(USB_MODULES) | {"hid", "hid-generic", "usbhid"}
        self.assertEqual(set(DESKTOP_MODULES), allowed)
        self.assertEqual({p for p in files if p.endswith(".ko")}, {f"drivers/{n}.ko" for n in allowed})
        self.assertFalse(any("nvme" in p or "vmd" in p for p in files))
        for params in ({}, dict(pair=tag), dict(system_hash=root)):
            with self.assertRaises(ValueError):
                initramfs(b"init", modules, desktop=True, **params)

    def test_shared_capacity_and_input_receipt(self):
        checks = ["Single removable USB partition", "USB keyboard drivers", "Paired USB and boot stage",
                  "Ubuntu image and home state", "Temporary UTC adjustment", "Prepared writable home",
                  "Xorg, IceWM, D-Bus and user desktop", "24 MiB blocked by NTFS reserve",
                  "24 MiB retry allowed and data verified", "Shared allocation, TRIM and markers",
                  "Home and Ubuntu root unmounted", "Single boot complete", "NTFS and USB unmounted",
                  "Nested Linux boot"]
        lines = ["  OK     " + s for s in checks] + [
            "  X server ready", "  Inputs AT 0 USB 1   Option 2 / keyboard",
            "  Direct NTFS 112 MiB   Linux 80 MiB   Reserve 40 MiB",
            "  Start                242484   125536",
            "  Direct write         127796   125536",
            "  Linux write           45876    43616",
            "  Direct delete        160564    43616",
            "  Linux retry          135988    19040",
            "  Linux TRIM           242484   125536",
            "  RESULT PASS", "  Powering off"]
        self.assertEqual(shared_result(lines, "2", "usb")[2], (45876, 43616))
        for i in range(len(lines)):
            with self.assertRaises(ValueError):
                shared_result(lines[:i] + lines[i+1:], "2", "usb")
        for key, fixture in ((None, "usb"), ("2", "both"), ("3", "usb"), ("2", "none")):
            with self.assertRaises(ValueError):
                shared_result(lines, key, fixture)
        for old, new in (("45876", "40000"), ("43616", "23000"), ("135988", "160564"),
                         ("242484", "250000"), ("keyboard", "timer"), ("19040", "0")):
            with self.assertRaises(ValueError):
                shared_result([s.replace(old, new) for s in lines], "2", "usb")

    def test_journal_reservation(self):
        bitmap = journal_map([32, 33, 100])
        self.assertEqual(len(bitmap), 40960)
        self.assertEqual([i for i, value in enumerate(bitmap) if value], [32, 33, 100])
        for invalid in ([], [1, 1], [-1], [0], [40960]):
            with self.assertRaises(ValueError):
                journal_map(invalid)

    def test_alpine_uses_a_pinned_root_and_only_usb_drivers(self):
        modules = dict.fromkeys({**USB_MODULES, **MODULES}, b"module")
        tag, root = bytes(range(32)), bytes(range(32, 64))
        files = self.unpack(initramfs(b"init", modules, pair=tag, system_hash=root))
        self.assertEqual(files["system.sha"][2], root)
        self.assertEqual(files["pair.id"][2], tag)
        self.assertEqual({key for key in files if key.endswith(".ko")},
                         {"drivers/" + name + ".ko" for name in USB_MODULES})
        self.assertEqual([f[1] for f in files.values() if stat.S_ISBLK(f[0])],
                         [[7, 0], [7, 1], [7, 2]])
        for pair, digest in ((None, root), (tag, root[:-1])):
            with self.assertRaises(ValueError):
                initramfs(b"init", modules, pair=pair, system_hash=digest)

    def test_alpine_receipt_requires_nested_userspace_and_clean_shutdown(self):
        evidence = ["  OK     " + item for item in (
            "Single removable USB partition", "Paired USB and boot stage",
            "Alpine image and home state", "Temporary UTC adjustment",
            "Alpine 3.22.8 PID 1, shell, apk and syslog", "Previous boot: all 32 MiB verified",
            "Home and Alpine root unmounted", "NTFS and USB unmounted", "Nested Linux boot")]
        evidence += ["  2 / 2     READ-ONLY BOOT", "  Sample SHA-256    1234567890abcdef...",
                     "  RESULT PASS", "  Powering off"]
        self.assertEqual(alpine_result(evidence, "B"), "1234567890abcdef")
        for i in range(len(evidence)):
            with self.assertRaises(ValueError):
                alpine_result(evidence[:i] + evidence[i+1:], "B")
        for phase in ("A", "mismatch", "clock", "early", "tamper"):
            with self.assertRaises(ValueError):
                alpine_result(evidence, phase)

    def test_alpine_negative_control_must_stop_before_root_switch(self):
        evidence = ["  OK     Single removable USB partition", "  CHECK  Alpine image and home state",
                    "  RESULT CHECK", "  Powering off"]
        self.assertIsNone(alpine_result(evidence, "tamper"))
        with self.assertRaises(ValueError):
            alpine_result(evidence, "clock")
        with self.assertRaises(ValueError):
            alpine_result(evidence + ["  1 / 2     BOOT AND SAVE"], "tamper")

    def test_desktop_keyboard_timer_and_saved_wallpaper(self):
        common = ["  OK     " + item for item in (
            "Single removable USB partition", "Paired USB and boot stage",
            "Ubuntu image and home state", "Temporary UTC adjustment",
            "Xorg, IceWM, D-Bus and user desktop", "Home and Ubuntu root unmounted",
            "NTFS and USB unmounted", "Nested Linux boot")]
        common += ["  X server ready", "  Sample SHA-256    1234567890abcdef...",
                   "  RESULT PASS", "  Powering off"]
        for phase in ("A", "B"):
            stage = (["  1 / 2     BOOT AND SAVE", "  OK     Prepared writable home",
                      "  OK     Saved and checked 32 MiB in /home", "  OK     Next boot is read-only"]
                     if phase == "A" else ["  2 / 2     READ-ONLY BOOT",
                                           "  OK     Previous boot: all 32 MiB verified"])
            for key, name in [(None, "Lagoon"), ("1", "Lagoon"), ("2", "Ember"), ("3", "Iris")]:
                source = "disk" if phase == "B" else "keyboard" if key else "timer"
                line = f"  Wallpaper         {name} / {source}"
                report = common + stage + [line]
                self.assertEqual(system_result(report, phase, desktop=True, key=key), "1234567890abcdef")
                for i in range(len(report)):
                    with self.assertRaises(ValueError):
                        system_result(report[:i] + report[i+1:], phase, desktop=True, key=key)
                for bad in (report + [line], report + ["  CHECK  Bad handoff"], report[:-1] + [
                        line.replace(source, "other")]):
                    with self.assertRaises(ValueError):
                        system_result(bad, phase, desktop=True, key=key)
                with self.assertRaises(ValueError):
                    system_result(report, phase, desktop=True, key="3" if key != "3" else "2")

    def test_desktop_tamper_stops_before_starting_x(self):
        evidence = ["  OK     Single removable USB partition", "  CHECK  Ubuntu image and home state",
                    "  RESULT CHECK", "  Powering off"]
        self.assertIsNone(system_result(evidence, "tamper", desktop=True))
        self.assertIsNone(system_result(evidence, "sample", desktop=True))
        with self.assertRaises(ValueError):
            system_result(evidence + ["  X server ready"], "tamper", desktop=True)
        with self.assertRaises(ValueError):
            alpine_result(evidence, "tamper")

    def test_desktop_inputs_pinned(self):
        lock = Path(__file__).resolve().parents[1] / "diagnostic/desktop.sha256"
        names = set()
        for row in lock.read_text().splitlines():
            digest, filename = row.split("  ")
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
            self.assertRegex(filename, r"^[a-z0-9+.-]+_[^/ ]+_(amd64|all)\.deb$")
            package = filename.split("_")[0]
            self.assertNotIn(package, names)
            names.add(package)
        self.assertTrue({"icewm", "dbus-daemon", "xserver-xorg-core", "xterm", "busybox-static"} <= names)

    def test_cycle_receipts_bound_to_boot(self):
        example = "CYCLE 2 3 249655296 216100864\nLAB PASS\n"
        self.assertEqual(receipt(example, 2, 3), (249655296, 216100864))
        for bad in (example*2, example.replace("2 3", "1 2"), example.replace("PASS", "CHECK"),
                    example.replace("216100864", "249655296")):
            with self.assertRaises(ValueError):
                receipt(bad, 2, 3)

    @patch("diagnostic.persistence.subprocess.run")
    def test_usb_offline_check_stops_on_clock_warnings_even_with_exit_zero(self, run):
        check = run.return_value
        check.returncode = 0
        check.stdout = "Pass 5: Checking group summary information\n"
        check_ext4(Path("."))
        self.assertEqual(run.call_args.args[0], ["e2fsck", "-fn", "root.ext4"])
        self.assertEqual(run.call_args.kwargs["env"]["LC_ALL"], "C")
        for field in ("mount", "write"):
            check.stdout = f"Superblock last {field} time is in the future.\n"
            with self.assertRaisesRegex(ValueError, "clock warning"):
                check_ext4(Path("."))
        check.returncode = 4
        check.stdout = "Filesystem still has errors"
        with self.assertRaisesRegex(ValueError, "offline ext4 check failed"):
            check_ext4(Path("."))

    def test_persistent_usb_requires_an_independent_read(self):
        evidence = ["  OK     Single removable USB partition", "  OK     USB persistence stage",
                    "  OK     Paired scratch image, read-only", "  OK     Final read-only verification",
                    "  USB image NTFS free KiB    211036 -> 243804", "  RESULT PASS", "  Powering off"]
        with self.assertRaises(ValueError):
            result(evidence, "B")
        evidence.append("  OK     Previous boot: every byte verified")
        self.assertEqual(result(evidence, "B"), (211036, 243804))
        for phase in ("A", "C", "mismatch"):
            with self.assertRaises(ValueError):
                result(evidence, phase)

    def test_mint_driver_and_storage_receipts(self):
        self.assertEqual(driver("blacklist ntfs3\nalias fs_ntfs ntfs3"), "ntfs-3g")
        self.assertEqual(driver("alias fs_ntfs ntfs3"), "ntfs3")
        check_space(100*MIB, 68*MIB, 99*MIB)
        verify_capacity("  NTFS free KiB    259076 -> 226276 -> 259012")
        for values in [(100, 68, 68), (100, 68, 98), (100, 70, 100)]:
            with self.assertRaises(RuntimeError):
                check_space(*(v * MIB for v in values))
            with self.assertRaises(ValueError):
                verify_capacity("  NTFS free KiB    " + " -> ".join(str(v * 1024) for v in values))

    def test_scratch_rejects_aliases(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve()
            good = path / "original"
            good.touch()
            verify_file(good, path)
            alias = path / "alias"
            alias.symlink_to(good)
            with self.assertRaises(RuntimeError):
                verify_file(alias, path)
            (path / "second").hardlink_to(good)
            with self.assertRaises(RuntimeError):
                verify_file(good, path)

    def test_requires_evidence_for_each_drive(self):
        stats = dict(rd_bytes=4096, wr_bytes=0, wr_operations=0, unmap_operations=0,
                     unmap_bytes=0, failed_wr_operations=0, invalid_wr_operations=0)
        def drives(**overrides):
            return [dict(device="ssd", stats={**stats, **overrides}), dict(device="stick", stats=stats)]

        self.assertEqual(disk_stats(drives(), {"ssd", "stick"}), {"ssd": 4096, "stick": 4096})
        for key in stats:
            with self.subTest(counter=key), self.assertRaises(ValueError):
                disk_stats(drives(**{key: 0 if key == "rd_bytes" else 1}), {"ssd", "stick"})
        with self.assertRaises(ValueError):
            disk_stats(drives()[1:], {"ssd", "stick"})
        self.assertEqual(disk_stats(drives(rd_bytes=0), {"ssd", "stick"}, True)["ssd"], 0)
        for override in ({}, {"rd_bytes": 0, "wr_operations": 1}):
            with self.assertRaises(ValueError):
                disk_stats(drives(**override), {"ssd", "stick"}, True)
        with self.assertRaises(ValueError):
            disk_stats(drives(rd_bytes=0)[1:], {"ssd", "stick"}, True)

    def test_partial_results_do_not_pass(self):
        with self.assertRaises(ValueError):
            check_output(["  RESULT PASS", "  Powering off"], 7)
