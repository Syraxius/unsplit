"""Host-side checks for the isolated persistent GRUB option."""
import re
import shutil
import subprocess
import unittest

from diagnostic.internal import grub_hook, grub_menu
from diagnostic.trial import build


class InternalTrial(unittest.TestCase):
    uuid = "12345678-1234-1234-1234-0123456789ab"

    def test_entry_is_opt_in(self):
        entry = grub_menu(self.uuid, "ABCD-1234")
        self.assertEqual(re.findall("menuentry '([^']+)'", entry),
                         ["Windows", "Linux", "Linux (GRUB)"])
        self.assertIn("set timeout=-1", entry)
        self.assertIn("chainloader /EFI/Microsoft/Boot/bootmgfw.efi", entry)
        self.assertIn("--set=unsplitdev " + self.uuid, entry)
        self.assertIn("chainloader ($unsplitdev)/boot/unsplit-09.efi", entry)
        self.assertIn("export unsplit_original", entry)
        self.assertIn("configfile $prefix/grub.cfg", entry)
        self.assertIn('"$unsplit_original" != "yes"', grub_hook())
        for name in ("savedefault", "save_env", "recovery"):
            self.assertNotIn(name, entry)
        if shutil.which("grub-script-check"):
            for config in (entry, grub_hook()):
                subprocess.run(["grub-script-check"], input=config, text=True, check=True)

    def test_entry_rejects_untrusted_text(self):
        for uuid in ("", "aaaaaaaa", self.uuid + "\nsavedefault", self.uuid + " "):
            with self.assertRaises(ValueError):
                grub_menu(uuid, "ABCD-1234")
        with self.assertRaises(ValueError):
            grub_menu(self.uuid, "A123-45FF\nreboot")

    def test_persistent_mode_requires_both_identities(self):
        for token, identity in [(None, "a" * 64), ("b" * 64, ""), ("b" * 64, "x" * 64)]:
            with self.assertRaises(ValueError):
                build(None, None, {}, existing_token=token, persistent_uuid_hash=identity)
