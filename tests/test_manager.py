import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from manager.machine import transaction
from manager.store import BASE, Store
try:
    from .test_plan import pair
except ImportError:
    from test_plan import pair

CLI = Path(__file__).resolve().parents[1] / "unsplit"


class CommandLine(unittest.TestCase):
    def call(self, *args):
        return subprocess.run([sys.executable, "-IB", CLI, *args], capture_output=True, text=True)

    def test_read_only_decision(self):
        with tempfile.TemporaryDirectory() as d:
            one, two = Path(d) / "l", Path(d) / "w"
            mint, windows = pair()
            one.write_text(json.dumps(mint))
            two.write_text(json.dumps(windows))
            missing = self.call("plan", "--linux", one)
            self.assertEqual(missing.returncode, 2, missing.stderr)
            self.assertIn("windows_report_required", json.loads(missing.stdout)["blockers"])
            result = self.call("plan", "--linux", one, "--windows", two)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(json.loads(result.stdout)["live_writes"])
            self.assertEqual(sorted(Path(d).iterdir()), [one, two])
            self.assertEqual(json.loads(two.read_text()), windows)
            two.write_text('{"schema":1,"schema":2}')
            self.assertEqual(self.call("plan", "--linux", one, "--windows", two).returncode, 1)

    def test_no_live_target(self):
        for action in ("install", "migrate", "reclaim", "uninstall"):
            output = self.call(action, "--device", "/dev/example")
            self.assertEqual(output.returncode, 2)
        self.assertEqual(self.call("reclaim").returncode, 2)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name).resolve() / "lab"
        self.store = Store(self.root)
        with self.store.locked(create=True) as db:
            vm = db.new()
            for item in BASE:
                (vm / item).write_text("synthetic " + item)
            db.publish(vm, "dual", history=["xa", "xb"], samples={"xa": "x", "xb": "y"})
            self.origin = db.current()
        access = patch("manager.machine.os.access", return_value=True)
        access.start()
        self.addCleanup(access.stop)
        space = patch("manager.machine.shutil.disk_usage", return_value=SimpleNamespace(free=2**40))
        space.start()
        self.addCleanup(space.stop)

    def action(self, action, **opts):
        return transaction(SimpleNamespace(lab=self.root, action=action, **opts))

    def test_interruption_before_windows_receipt(self):
        def damaged(*_):
            Path("disk.raw").write_text("damaged")
            raise ValueError("unverified")
        with patch("manager.machine.session"), patch("manager.machine.runner.verify_windows", damaged):
            with self.assertRaises(ValueError):
                self.action("verify")
        self.assertEqual(self.action("recover", rollback=False)["generation"], self.origin["id"])
        with self.store.locked() as db:
            self.assertEqual(db.current(), self.origin)

    def test_removal_confirm_and_rollback(self):
        with patch("manager.machine.runner.remove") as remove:
            with self.assertRaises(ValueError):
                self.action("uninstall", confirm="stale")
            remove.assert_not_called()
            result = self.action("uninstall", confirm=self.origin["id"])
            remove.assert_called_once()
        self.assertEqual(result["status"], "windows")
        self.assertEqual(self.action("recover", rollback=True)["generation"], self.origin["id"])
