"""Read-only preview policy and desktop messaging."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from installer import planner
from manager.plan import GIB, load


class PlannerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.paths = [self.base / name for name in ("linux", "windows")]
        self.records = [load(planner.BASE / ("sample-" + p.name + ".json")) for p in self.paths]
        for item in self.records:
            del item["sample"]

    def compare(self):
        for path, record in zip(self.paths, self.records):
            path.write_text(json.dumps(record), encoding="utf-8-sig")
        return planner.estimate(*self.paths)

    def test_example_never_inspects_disks(self):
        with patch.object(planner, "linux_report", side_effect=AssertionError):
            report = planner.estimate(demo=True)
            self.assertTrue(report["sample"])
            self.assertEqual(report["staging_estimate_bytes"], 96*GIB)
            self.assertEqual(report["blockers"], [])
            self.assertFalse(report["reclaim_authorized"])
            self.assertFalse(report["live_writes"])
            self.assertFalse(report["firmware_changes"])
            self.assertTrue(any("recovery partition" in line for line in planner.summary(report)[1]))
            with self.assertRaises(ValueError):
                planner.estimate(windows="test", demo=True)

    def test_real_and_sample_separation(self):
        self.assertFalse(self.compare()["sample"])
        self.records[1]["sample"] = True
        with self.assertRaises(ValueError):
            self.compare()
        self.records[1] = None
        with self.assertRaises(ValueError):
            self.compare()

    def test_windows_space_and_recovery(self):
        self.records[1].update(free=90*GIB - 1, encryption="protected", healthy=False,
                               hibernation_disabled=False)
        report = self.compare()
        self.assertEqual(report["additional_gib_to_free_on_windows"], 7)
        self.assertTrue(set(report["blockers"]) <= planner.NOTES.keys())
        self.assertIn("physical_unlock_not_qualified", report["blockers"])
        self.assertIn("ntfs_health_unconfirmed", report["blockers"])
        self.assertIn("full_shutdown_required", report["blockers"])
        self.assertIn("7 GiB", " ".join(planner.summary(report)[1]))
        self.assertFalse(report["reclaim_authorized"])

    def test_mismatched_layout(self):
        self.records[1]["bytes"] += GIB
        with self.assertRaisesRegex(ValueError, "geometry"):
            self.compare()

    def test_linux_only(self):
        with patch.object(planner, "linux_report", return_value=self.records[0]):
            report = planner.estimate()
        self.assertIsNone(report["windows_free_bytes"])
        self.assertIn("windows_report_required", report["blockers"])

    def test_untrusted_reports(self):
        target, link = self.paths
        for text in ('{"a":0,"a":1}', '["bad", NaN]', ' '*65537, '['*2000 + ']'*2000):
            target.write_text(text)
            with self.assertRaises(ValueError):
                load(target)
        target.write_text("{}")
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            load(link)
