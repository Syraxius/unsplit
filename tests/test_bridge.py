import contextlib
import io
import unittest
from research.bridge import runner


class Session(unittest.TestCase):
    sample = "1234abcd" * 8
    log = f"""PASS Linux Secure Boot
START slot=xa
PASS external key drive absent
PASS TPM credential released
PASS late credential release refused
Opening lab volume
PASS authorized BitLocker open
Pass 5: Checking group summary information
GUARD ntfs=900000 ext4=637856 emergency=65536 old=0 target=4096
OBSERVE 6.8.0-31-generic
/dev/loop0 / ext4 rw,relatime
PASS scratch 32 MiB session=same
PASS cinnamon + Calculator ext4 {sample}
Pass 5: Checking group summary information
PASS desktop checked encrypted shutdown
"""

    def check(self, log, image="xa", previous=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return runner.check_session(log, image, previous)

    def test_first_and_subsequent_session(self):
        self.assertEqual(self.check(self.log), self.sample)
        alt = self.log.replace("generic", "lowlatency").replace("same", "changed")
        self.assertEqual(self.check(alt, "upgrade", self.sample), self.sample)
        ubuntu = self.log.replace("generic", "lowlatency").replace("xa", "xb").replace("cinnamon", "gnome-shell")
        self.assertEqual(self.check(ubuntu, "xb"), self.sample)
        for choice, prior in (("xa", self.sample), ("upgrade", "0" * 64), ("upgrade", None)):
            with self.assertRaises(ValueError):
                self.check(alt, choice, prior)

    def test_invalid_evidence(self):
        for corrupt in ("FAIL boot", "START slot=xb", "OBSERVE wrong", "PASS scratch 32 MiB session=changed"):
            with self.assertRaises(ValueError):
                self.check(self.log + corrupt + "\n")
        for line in self.log.splitlines():
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.check(self.log.replace(line, "", 1))
        for field, value in (("637856", "899999"), ("637856", "65535"), ("emergency=65536", "emergency=1"),
                             ("session=same", "session=changed"), ("cinnamon", "gnome-shell"),
                             ("rw,", "ro,"), ("slot=xa", "slot=xb"), (self.sample, "bad")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check(self.log.replace(field, value))

    def test_wrong_order(self):
        first, last = "PASS Linux Secure Boot", "PASS desktop checked encrypted shutdown"
        with self.assertRaises(ValueError):
            self.check(self.log.replace(first, "SWAP").replace(last, first).replace("SWAP", last))
        with self.assertRaises(ValueError):
            self.check(self.log.replace("Pass 5:", "", 1) + "Pass 5:\n")
