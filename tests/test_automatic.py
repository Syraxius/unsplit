"""End-to-end policy checks with disposable directories and simulated mount flags."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from diagnostic import automatic, verification_kit
from manager import equivalence as eq, evidence as ev
from test_equivalence import boot, populate


class Automatic(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        self.source = self.root / "source"
        self.target = self.root / "copy"
        self.runtime = self.root / "run"
        self.runtime.mkdir()
        populate(self.source)
        populate(self.target)
        self.source_uuid = str(uuid4())
        self.src = ev.scan(self.source, ev.sha(UUID(self.source_uuid).bytes))
        self.dst = ev.scan(self.target, ev.sha(uuid4().bytes))
        self.before = boot(self.src, False)
        self.after = boot(self.dst, True)
        self.after["boot"] = ev.boot_id()
        self.after["readonly"] = [self.src["volume"]]
        self.record = dict(source=self.src, copy=self.dst, before=self.before)
        self.enterContext(patch.object(eq, "RUNTIME", self.runtime))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_handoff_and_atomic_publication(self):
        self.assertEqual(eq.status()["verdict"], "INCOMPLETE")
        automatic.save(self.runtime / "evidence.json", self.record)
        report = automatic.finish(self.runtime, self.after)
        self.assertEqual(eq.status(), report)
        self.assertEqual(report["verdict"], "PASS")
        self.assertFalse((self.runtime / "report.tmp").exists())
        self.assertEqual(eq.load(self.runtime / "after.json"), self.after)
        with self.assertRaises(FileExistsError):
            automatic.finish(self.runtime, self.after)
        report["checks"]["storage"] = "changed"
        (self.runtime / "report.json").write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            eq.status()

    def test_windows_staged_report_without_original_observation(self):
        automatic.save(self.runtime / "trees.json", dict(source=self.src, copy=self.dst))
        report = automatic.finish(self.runtime, self.after)
        self.assertEqual(eq.status(), report)
        self.assertEqual(report["verdict"], "INCOMPLETE")
        self.assertFalse(report["reclaim_authorized"])
        automatic.save(self.runtime / "evidence.json", self.record)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            eq.status()

    def test_baseline_problems_are_visible_without_blocking_an_exact_copy(self):
        self.before["clock_jump"] = True
        automatic.save(self.runtime / "evidence.json", automatic.checked_record(self.record))
        automatic.finish(self.runtime, self.after)
        self.assertEqual(eq.status()["blockers"], ["clock"])
        self.assertIn("original clock", eq.status()["notes"][0])

    def test_no_pass_for_legacy_or_failed_collection(self):
        (self.runtime / "legacy").touch()
        automatic.finish(self.runtime, self.after)
        self.assertEqual(eq.status()["verdict"], "INCOMPLETE")
        self.assertFalse(eq.status()["reclaim_authorized"])
        (self.runtime / "report.json").unlink()
        with (patch.object(automatic, "RUNTIME", self.runtime),
              patch.object(automatic, "boot_snapshot", side_effect=OSError),
              patch.object(sys, "argv", ["check.pyz", "observe"]),
              patch.object(os, "umask"), self.assertRaises(OSError)):
            automatic.main()
        self.assertEqual(eq.status()["verdict"], "INCOMPLETE")

    def test_missing_or_mixed_observations(self):
        automatic.check_source(self.source_uuid, self.before)
        with self.assertRaisesRegex(ValueError, "baseline"):
            automatic.check_source(str(uuid4()), self.before)
        for before in (None, self.after, self.before | {"volume": "a"*64},
                       self.before | {"image": "1"*64}):
            with self.assertRaises(ValueError):
                automatic.checked_record(self.record | {"before": before})
        automatic.save(self.runtime / "evidence.json", self.record)
        with self.assertRaises(ValueError):
            automatic.finish(self.runtime, self.after | {"volume": "9"*64})
        self.assertFalse((self.runtime / "report.json").exists())

    def test_offline_gate_fails_for_each_digest(self):
        for key in eq.DIGESTS:
            with self.subTest(key=key), patch.dict(self.dst["hashes"], {key: "d"*64}):
                with self.assertRaisesRegex(ValueError, "copy differs"):
                    automatic.checked_record(self.record)
        with self.assertRaisesRegex(ValueError, "share a filesystem"):
            automatic.offline(self.source, self.target, self.source_uuid, str(uuid4()), self.before)

    def test_saved_report_cannot_replace_existing_files(self):
        evidence = self.runtime / "evidence.json"
        victim = self.root / "victim"
        victim.write_text("no change")
        evidence.symlink_to(victim)
        with self.assertRaises(FileExistsError):
            automatic.save(evidence, {})
        self.assertEqual(victim.read_text(), "no change")
        with self.assertRaises(ValueError):
            automatic.save(self.runtime / "large", {"x": "x"*65536})

    def test_packaged_observer_uses_the_same_policy_in_isolation(self):
        app = self.root / "observe.pyz"
        verification_kit.observer(app)
        policy = subprocess.check_output(
            [sys.executable, "-ISB", "-c",
             "import json,sys;sys.path.insert(0,sys.argv[1]);from manager.equivalence import POLICY;"
             "print(json.dumps(POLICY))", app], cwd=self.root, text=True)
        self.assertEqual(json.loads(policy), eq.POLICY)
