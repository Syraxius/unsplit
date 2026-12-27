"""Negative controls for the guest evidence. These tests never start a VM."""

import unittest

from lab import boot, check_linux, check_tpm, check_windows


WINDOWS = """SecureBoot True
Conversion Status: Used Space Only Encrypted
Percentage Encrypted: 100.0%
Encryption Method: XTS-AES 128
Protection Status: Protection On
Key Protectors:
    TPM
    External Key
PASS windows
"""
START = """PASS Linux Secure Boot
START slot=xa
"""
DENIED = START + "REFUSE no external key, Windows volume not opened\n"
LINUX = START + """Opening lab volume
PASS authorized BitLocker open
Pass 5: Checking group summary information
/dev/loop0 / ext4 rw,relatime 0 0
/dev/dm-0 /host ntfs3 rw,nosuid,nodev,noexec 0 0
PASS root=xa kernel=version-A Alpine=3.22.8
""" + "a" * 64 + """  /keep
Pass 5: Checking group summary information
PASS encrypted shutdown
"""
NO_DRIVE = "PASS external key drive absent\n"
RELEASE = "PASS TPM credential released\n"
CLOSED = "PASS late credential release refused\n"
SEALED = START + CLOSED + "PASS TPM enrollment round trip\n"
BLOCKED = START + NO_DRIVE + "REFUSE no matching PCR signature, Windows volume not opened\n"
AUTO = LINUX.replace(START, START + NO_DRIVE + RELEASE + CLOSED)


class MeasuredBoot(unittest.TestCase):
    def test_only_provisioning_can_have_a_startup_drive(self):
        check_tpm(SEALED, "seal")
        with self.assertRaisesRegex(ValueError, "unexpected key drive"):
            boot("test", "xa.raw", direct_linux=True, linux_token="key.raw")
        for report in (SEALED + NO_DRIVE, SEALED + RELEASE, SEALED.replace(CLOSED, ""),
                       SEALED + "Opening lab volume"):
            with self.assertRaises(ValueError):
                check_tpm(report, "seal")

    def test_unapproved_image_reaches_early_userspace_and_stops(self):
        check_tpm(BLOCKED, "refuse")
        for report in (DENIED, BLOCKED + RELEASE, BLOCKED + "/dev/dm-0",
                       BLOCKED + "Opening lab volume", BLOCKED + "PASS root=xa",
                       BLOCKED.replace(NO_DRIVE, ""), BLOCKED.replace(START, "")):
            with self.assertRaises(ValueError):
                check_tpm(report, "refuse")

    def test_signed_phase_must_close_before_open(self):
        self.assertEqual(check_tpm(AUTO, "open"), ("version-A", "a" * 64))
        for report in (LINUX, AUTO.replace(NO_DRIVE, ""), AUTO.replace(CLOSED, ""),
                       AUTO.replace(RELEASE, ""), AUTO.replace(CLOSED, "") + CLOSED,
                       AUTO.replace(RELEASE + CLOSED, CLOSED + RELEASE), AUTO + RELEASE):
            with self.assertRaises(ValueError):
                check_tpm(report, "open")

    def test_kernel_switch_must_preserve_root_data(self):
        next_boot = AUTO.replace("version-A", "version-B").replace("PASS root", "/keep: OK\nPASS root")
        before = check_tpm(AUTO, "open")
        self.assertEqual(check_tpm(next_boot, "open", expected=("version-B", before[1])),
                         ("version-B", before[1]))
        with self.assertRaises(ValueError):
            check_tpm(next_boot, "open", expected=before)
        with self.assertRaises(ValueError):
            check_tpm(next_boot, "open", expected=("version-B", "b" * 64))


class LabReceipts(unittest.TestCase):
    def test_windows_protection(self):
        check_windows(WINDOWS)
        for field in ("Protection On", "100.0%", "XTS-AES", "SecureBoot True",
                      "TPM", "External Key", "Used Space Only Encrypted", "PASS windows"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_windows(WINDOWS.replace(field, "missing"))

    def test_last_status_and_errors(self):
        for report in (WINDOWS + WINDOWS.replace("Protection On", "Protection Off"),
                       WINDOWS + "    Clear Key", "ERROR: enrollment failed\n" + WINDOWS):
            with self.assertRaises(ValueError):
                check_windows(report)

    def test_windows_sees_exact_handoffs(self):
        report = WINDOWS + "Linux checked xa\nLinux checked xb\n"
        check_windows(report, history=("xa", "xb"))
        for history in ((), ("xb", "xa"), ("xa", "xb", "xa")):
            with self.assertRaises(ValueError):
                check_windows(report, history=history)

    def test_missing_token_stops_before_open(self):
        check_linux(DENIED, "xa", deny=True)
        for report in (START, DENIED + "Opening lab volume", DENIED + "PASS authorized BitLocker open",
                       DENIED + "/dev/dm-0", DENIED + "FAIL", LINUX):
            with self.assertRaises(ValueError):
                check_linux(report, "xa", deny=True)

    def test_mount_and_shutdown_required(self):
        for field in ("PASS Linux Secure Boot", "START slot=xa", "PASS authorized BitLocker open",
                      "ext4 rw", "ntfs3 rw", "Pass 5:", "PASS encrypted shutdown", "root=xa"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_linux(LINUX.replace(field, "missing", 1), "xa")

    def test_persistence_per_install(self):
        first = check_linux(LINUX, "xa")
        repeat = LINUX.replace("PASS root", "/keep: OK\nPASS root")
        self.assertEqual(check_linux(repeat, "xa", expected=first), first)
        for report in (LINUX, repeat.replace("a" * 64, "b" * 64),
                       repeat.replace("version-A", "version-B"), repeat.replace("xa", "xb")):
            with self.assertRaises(ValueError):
                check_linux(report, "xa", expected=first)


if __name__ == "__main__":
    unittest.main()
