"""Compile just the policy reader. These tests cannot change the system clock."""
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zoneinfo import available_timezones, ZoneInfo

SOURCE = Path(__file__).resolve().parents[1] / "diagnostic/trial-clock.c"


class ClockPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.binary = Path(work.name) / "read-policy"
        subprocess.run([os.environ.get("CC", "cc"), "-static", "-Wall", "-Wextra", "-Werror",
                        "-DTRIAL_CLOCK_TEST", SOURCE, "-o", cls.binary], check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "etc").mkdir()
        self.adj = self.root / "etc/adjtime"
        self.zone = self.root / "etc/localtime"
        self.adj.write_text("0.0 0 0.0\n0\nLOCAL\n")

    def read(self, month=1, *, fail=False, policy=None):
        raw = datetime(2027, month, 15, 12, tzinfo=timezone.utc)
        result = subprocess.run([self.binary, self.root, str(int(raw.timestamp())), *([] if policy is None else [policy])],
                                env={"TZ": "UTC"}, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, int(fail), result.stdout + result.stderr)
        return result.stdout.strip()

    def test_restart_requires_agreement_with_windows(self):
        shutil.copyfile("/usr/share/zoneinfo/Asia/Singapore", self.zone)
        self.assertEqual(self.read(policy="L-480"), "LOCAL 480")
        for policy in ("U+000","L+480","L-420","L+000",""):
            self.read(fail=True,policy=policy)
        shutil.copyfile("/usr/share/zoneinfo/America/New_York", self.zone)
        self.assertEqual(self.read(7,policy="L+240"), "LOCAL -240")
        self.read(7,policy="L+300",fail=True)
        self.adj.unlink()
        self.read(policy="L-480",fail=True)
        self.assertEqual(self.read(policy="U+000"),"UTC 0")

    def test_missing_and_utc_leave_time_alone(self):
        self.adj.unlink()
        self.zone.symlink_to("/not/available")
        self.assertEqual(self.read(), "UTC 0")
        for mode in ("", "0\n0\n", "0\n0\nUTC\n", "0\r\n0\r\nUTC\r\n"):
            self.adj.write_text(mode)
            self.assertEqual(self.read(), "UTC 0")

    def test_daylight_saving_and_partial_hours(self):
        for zone, winter, summer in (("America/New_York", -300, -240),
                                     ("Australia/Lord_Howe", 660, 630),
                                     ("Asia/Kathmandu", 345, 345),
                                     ("Europe/London", 0, 60)):
            with self.subTest(zone=zone):
                shutil.copyfile(Path("/usr/share/zoneinfo") / zone, self.zone)
                self.assertEqual(self.read(), f"LOCAL {winter}")
                self.assertEqual(self.read(7), f"LOCAL {summer}")

    def test_links_use_the_selected_root(self):
        # A valid host file at the same path must never influence the result.
        dest = self.root / "usr/share/zoneinfo/Asia/Singapore"
        dest.parent.mkdir(parents=True)
        self.zone.symlink_to("/usr/share/zoneinfo/Asia/Singapore")
        self.read(fail=True)
        shutil.copyfile("/usr/share/zoneinfo/Asia/Jakarta", dest)
        self.assertEqual(self.read(), "LOCAL 420")
        self.zone.unlink()
        self.zone.symlink_to("../usr/share/zoneinfo/Asia/Singapore")
        shutil.copyfile("/usr/share/zoneinfo/Asia/Singapore", dest)
        self.assertEqual(self.read(), "LOCAL 480")

    def test_installed_zone_rules_match_independent_reader(self):
        for zone in sorted(available_timezones() - {"localtime", "posixrules"}):
            data = Path("/usr/share/zoneinfo") / zone
            if not data.is_file():
                continue  # Python may have extra zones from its own tzdata package.
            shutil.copyfile(data, self.zone)
            with data.open("rb") as file:
                rules = ZoneInfo.from_file(file)
            for month in (1, 7):
                instant = datetime(2027, month, 15, 12, tzinfo=timezone.utc)
                minutes = int(instant.astimezone(rules).utcoffset().total_seconds() / 60)
                with self.subTest(zone=zone, month=month):
                    self.assertEqual(self.read(month), f"LOCAL {minutes}")

    def test_broken_or_special_files_stop(self):
        self.read(fail=True)
        for data in (b"not a zone", b"TZif" + bytes(64),
                     Path("/usr/share/zoneinfo/Asia/Jakarta").read_bytes()[:60]):
            self.zone.write_bytes(data)
            self.read(fail=True)
        self.zone.unlink()
        os.mkfifo(self.zone)
        self.read(fail=True)
        self.zone.unlink()
        shutil.copyfile("/usr/share/zoneinfo/Etc/UTC", self.zone)
        for bad in (b"0\n0\nINVALID", b"0\n0\nLOCAL\x00", bytes(4097)):
            self.adj.write_bytes(bad)
            self.read(fail=True)
        self.adj.unlink()
        self.adj.symlink_to("/broken")
        self.read(fail=True)
