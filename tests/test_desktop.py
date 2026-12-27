import contextlib
import io
import unittest

from research.desktop.desktop import check

START = "PASS Secure Boot entry=main kernel=6.8.0-31-generic\n"
APP = "PASS scratch 32 MiB session=changed\nPASS GNOME Shell + Calculator ext4 " + "f" * 64 + "\n"
CLEAN = "PASS desktop checked shutdown\n"


class MenuReceipts(unittest.TestCase):
    def test_session_evidence(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check(START + APP + CLEAN, "main"), "f" * 64)
            self.assertEqual(check(START + APP.replace("changed", "same") + CLEAN,
                                   "main", first=True), "f" * 64)
            check(START + "PASS Ubuntu Desktop installed", "main", install=True)

    def test_failures(self):
        for log in (APP + CLEAN, START + START + APP + CLEAN, CLEAN + START + APP,
                    START + APP.replace("changed", "same") + CLEAN,
                    START + APP.replace("32 MiB", "1 MiB") + CLEAN,
                    START + APP + CLEAN + CLEAN, START + APP, START + CLEAN, START + APP + APP + CLEAN,
                    START + APP + CLEAN + "FAIL desktop", START.replace("main", "fallback") + APP + CLEAN):
            with self.assertRaises(ValueError):
                check(log, "main")
