"""Disposable trees, simulated boot evidence and the public read-only CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from manager import equivalence as eq, evidence as ev
from manager.compare_equivalence import compare as check_model

CLI = Path(__file__).resolve().parents[1] / "unsplit"
STAMP = 1713134710123456789


def populate(root):
    for name in ("etc/fstab", "var/lib/dpkg/status", "usr/lib/systemd/systemd", "boot/vmlinuz-test",
                 "usr/lib/modules/test/display.ko", "home/doc", "home/\udcff", "usr/lib/helper.so"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode("utf-8", "surrogateescape"))
    (root / "home/other").hardlink_to(root / "home/doc")
    (root / "etc/absolute").symlink_to("/outside/unreadable")
    os.mkfifo(root / "home/pipe")
    normalize(root)


def normalize(root):
    for path in [root, *root.rglob("*")]:
        os.utime(path, ns=(STAMP, STAMP), follow_symlinks=False)


def boot(tree, trial):
    return dict(schema=eq.BOOT, role="trial" if trial else "original",
                boot=ev.sha(uuid4().bytes), volume=tree["volume"], release="test",
                image=tree["kernels"]["test"], pci=dict(count=10, digest="1"*64),
                usb=dict(count=3, digest="2"*64), services=dict.fromkeys(eq.SERVICES, "active"),
                failed=[], synced=True, clock_jump=False, storage=0, containers=0,
                handoff=True, protections=True, readonly=["a"*64] if trial else [])


class Trees(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.first, self.second = self.work / "a", self.work / "b"
        populate(self.first)
        populate(self.second)
        self.src = ev.scan(self.first, "a"*64)
        self.dst = ev.scan(self.second, "b"*64)
        self.before, self.after = boot(self.src, False), boot(self.dst, True)

    def result(self):
        return eq.compare(self.src, self.dst, self.before, self.after)

    def changed(self):
        normalize(self.second)
        self.dst = ev.scan(self.second, "b"*64)
        return set(self.result()["blockers"])

    def test_exact_copy_and_expected_handoff(self):
        self.assertEqual(self.src["hashes"], self.dst["hashes"])
        self.assertNotIn("home/doc", json.dumps(self.src))
        result = self.result()
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(result["checks"], eq.POLICY)
        self.assertFalse(result["reclaim_authorized"])
        self.assertIn("Expected differences", eq.display(result))
        self.assertIn("Missing evidence", eq.display(eq.compare(self.src, self.dst)))

    def test_automatic_status_requires_current_observations(self):
        with patch.object(eq, "RUNTIME", self.work):
            self.assertEqual(eq.status()["verdict"], "INCOMPLETE")
            self.after["boot"] = ev.boot_id()
            (self.work / "evidence.json").write_text(json.dumps(
                dict(source=self.src, copy=self.dst, before=self.before)))
            (self.work / "after.json").write_text(json.dumps(self.after))
            report = self.work / "report.json"
            report.write_text(json.dumps(self.result()))
            self.assertEqual(eq.status()["verdict"], "PASS")
            with patch.object(ev, "boot_id", return_value="f"*64), self.assertRaisesRegex(
                    ValueError, "another boot"):
                eq.status()
            (self.work / "after.json").write_text(json.dumps(self.after | {"clock_jump": True}))
            with self.assertRaisesRegex(ValueError, "differs"):
                eq.status()

    def test_automatic_status_cannot_pass_without_measurements(self):
        with patch.object(eq, "RUNTIME", self.work):
            report = self.work / "report.json"
            result = eq.incomplete("Collection failed")
            report.write_text(json.dumps(result))
            self.assertEqual(eq.status(), result)
            result.update(verdict="PASS", checks=eq.POLICY, blockers=[])
            report.write_text(json.dumps(result))
            with self.assertRaises(ValueError):
                eq.status()
            report.write_text("{}")
            with self.assertRaises(ValueError):
                eq.status()

    def test_same_size_change_in_module(self):
        path = self.second / "usr/lib/modules/test/display.ko"
        path.write_bytes(b"x" * path.stat().st_size)
        self.assertEqual(self.changed(), {"contents", "kernel", "packages"})

    def test_extra_missing_and_changed_package(self):
        (self.second / "home/\udcff").unlink()
        (self.second / "home/new").touch()
        (self.second / "var/lib/dpkg/status").write_text("altered")
        self.assertTrue({"contents", "packages"} <= self.changed())

    def test_mode_and_root_directory(self):
        self.second.chmod(0o700)
        self.first.chmod(0o755)
        self.src = ev.scan(self.first, "a"*64)
        self.assertEqual(self.changed(), {"metadata"})
        (self.second / "etc/fstab").chmod(0o600 if (self.first / "etc/fstab").stat().st_mode & 4 else 0o644)
        self.assertIn("configuration", self.changed())

    def test_subsecond_mtime_drift(self):
        time = STAMP + 1000
        os.utime(self.second / "etc/absolute", ns=(time, time), follow_symlinks=False)
        self.dst = ev.scan(self.second, "b"*64)
        self.assertEqual(set(self.result()["blockers"]), {"metadata", "configuration"})

    def test_extended_attributes_and_unreadable_metadata(self):
        with patch.object(ev.os, "listxattr", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.changed()
        try:
            os.setxattr(self.second / "home/doc", "user.example", b"different")
        except OSError:
            self.skipTest("fixture filesystem lacks user xattrs")
        self.assertEqual(self.changed(), {"metadata"})

    def test_links_and_unreadable_subtrees(self):
        other = self.second / "home/other"
        other.unlink()
        other.write_bytes((self.second / "home/doc").read_bytes())
        self.assertEqual(self.changed(), {"links"})
        absolute = self.second / "etc/absolute"
        absolute.unlink()
        absolute.symlink_to("/outside/another")
        self.assertTrue({"links", "configuration", "contents"} <= self.changed())
        with patch.object(ev.os, "listdir", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                ev.scan(self.second, "b"*64)

    def test_no_incomplete_copy_or_live_root(self):
        with self.assertRaises(ValueError):
            ev.scan(self.first / "home", "a"*64)
        with patch.object(ev.os, "geteuid", return_value=0):
            with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                ev.tree_snapshot("/")
        for changes in (dict(options="rw"), dict(children=[{}]), dict(fsroot="/home")):
            row = dict(fstype="ext4", fsroot="/", options="ro", uuid=str(uuid4()))
            with patch.object(ev, "command", return_value=json.dumps({"filesystems": [row | changes]})):
                with self.assertRaises(ValueError):
                    ev.mount(self.first, True)

    def test_reject_unpaired_and_malformed_evidence(self):
        with self.assertRaises(ValueError):
            eq.compare(self.src, self.src)
        for obj, key, bad in ((self.before, "role", "trial"), (self.after, "volume", self.src["volume"]),
                              (self.after, "boot", self.before["boot"]), (self.before, "extra", 5),
                              (self.before, "services", {}), (self.after, "synced", 1),
                              (self.after, "storage", False), (self.src, "kernels", {}),
                              (self.src, "hashes", {}), (self.src, "entries", 0)):
            with self.subTest(key=key), patch.dict(obj, {key: bad}), self.assertRaises(ValueError):
                self.result()

    def test_runtime_differences_fail_closed(self):
        for key, value, expected in (
            ("image", "f"*64, "running_kernel"), ("release", "different", "running_kernel"),
            ("protections", False, "protections"), ("handoff", False, "handoff"),
            ("readonly", ["c"*64], "protections"),
            ("failed", ["fwupd-refresh.service"], "services"), ("containers", 2, "containers"),
            ("storage", 2, "storage"), ("clock_jump", True, "clock"), ("synced", False, "clock"),
            ("pci", dict(count=10, digest="3"*64), "pci"),
            ("usb", dict(count=2, digest="2"*64), "usb"),
            ("services", self.after["services"] | {"bluetooth": "inactive"}, "services")):
            with self.subTest(key=key), patch.dict(self.after, {key: value}):
                self.assertEqual(self.result()["blockers"], [expected])
                self.assertEqual(self.result()["verdict"], "REVIEW REQUIRED")
        self.before["containers"] = self.after["containers"] = 2
        self.assertIn("containers", self.result()["blockers"])
        partial = eq.compare(self.src, self.dst, before=self.before)
        self.assertEqual(partial["verdict"], "REVIEW REQUIRED")
        self.assertEqual(partial["checks"]["containers"], "changed")

    def test_cli_round_trip(self):
        paths = []
        for key, obj in zip(("source", "copy", "before", "after"),
                            (self.src, self.dst, self.before, self.after)):
            file = self.work / (key + ".json")
            file.write_text(json.dumps(obj))
            paths.extend(["--" + key, str(file)])

        def call(*args):
            return subprocess.run([sys.executable, "-IB", CLI, "equivalence", "compare", *args],
                                  text=True, capture_output=True)

        partial = call(*paths[:4])
        self.assertEqual(partial.returncode, 2)
        self.assertEqual(json.loads(partial.stdout)["verdict"], "INCOMPLETE")
        success = call(*paths, "--text")
        self.assertEqual(success.returncode, 0, success.stderr)
        self.assertIn("PASS", success.stdout)
        file.write_text(json.dumps(self.after | {"clock_jump": True}))
        failure = call(*paths)
        self.assertEqual(failure.returncode, 2)
        self.assertEqual(json.loads(failure.stdout)["blockers"], ["clock"])
        file.write_text('{"schema":1,"schema":1}')
        self.assertEqual(call(*paths).returncode, 1)


class Observations(unittest.TestCase):
    def test_only_readonly_ext4_partitions_count(self):
        key = uuid4()
        ready = dict(uuid=str(key), ro=True, type="part", fstype="ext4")
        rows = [ready, ready | {"ro": False}, ready | {"fstype": "ntfs"},
                ready | {"type": "loop"}, ready | {"uuid": None}]
        with patch.object(ev, "command", return_value=json.dumps({"blockdevices": rows})):
            self.assertEqual(ev.readonly_partitions(), [ev.sha(key.bytes)])

    def test_trial_observation_from_simulated_system_services(self):
        args = ev.TRIAL_ARGS + ["systemd.mask=" + name for name in ev.MASKS]
        boot_id = str(uuid4())
        source_id = str(uuid4())
        files = {"/proc/cmdline": " ".join(args), "/proc/sys/kernel/random/boot_id": boot_id}

        def command(name, *flags):
            if name == "timedatectl":
                return "yes\n"
            if name == "lsblk":
                return json.dumps({"blockdevices": [
                    dict(type="part", fstype="ext4", uuid=source_id, ro=True)]})
            self.assertEqual(name, "systemctl")
            if flags[0] == "list-unit-files":
                return "".join(s + " masked-runtime enabled\n" for s in ev.MASKS)
            if flags[0] == "show":
                return "LoadState=loaded\nActiveState=active\n"
            self.assertEqual(flags[0], "list-units")
            return "fwupd-refresh.service loaded failed failed Refresh\n"

        process = MagicMock()
        process.stdout = [json.dumps(dict(__MONOTONIC_TIMESTAMP=0, __REALTIME_TIMESTAMP=99))]
        process.wait.return_value = 0
        with (patch.object(ev.os, "geteuid", return_value=0),
              patch.object(ev, "mount", return_value=("a"*64, "/dev/loop0")),
              patch.object(ev, "trial_handoff", return_value=True),
              patch.object(ev, "read_file", return_value="c"*64),
              patch.object(ev, "inventory", return_value=dict(digest="d"*64, count=1)),
              patch.object(ev, "command", side_effect=command),
              patch.object(Path, "read_text", lambda path: files[str(path)]),
              patch.object(subprocess, "Popen") as popen):
            popen.return_value.__enter__.return_value = process
            report = ev.boot_snapshot()
        self.assertTrue(report["protections"])
        self.assertEqual(report["role"], "trial")
        self.assertEqual(report["failed"], ["fwupd-refresh.service"])
        self.assertNotIn(boot_id, json.dumps(report))
        self.assertNotIn(source_id, json.dumps(report))

    def test_evaluator(self):
        for key in eq.POLICY:
            missing = eq.POLICY.copy()
            del missing[key]
            self.assertEqual(eq.decision(missing), "INCOMPLETE")
            for other in set(eq.STATES) - {eq.POLICY[key], "missing"}:
                self.assertEqual(eq.decision({key: other}), "REVIEW REQUIRED")
        with self.assertRaises(ValueError):
            eq.decision({"extra": "same"})
        with self.assertRaises(ValueError):
            check_model(["field|contents|same"])

    def test_exact_boot_policy(self):
        args = ev.TRIAL_ARGS + ["systemd.mask=" + name for name in ev.MASKS]
        self.assertTrue(ev.check_args(list(reversed(args)), True))
        for bad in (args[1:], args[:-1], args + ["rw"], args + [args[0]], args + ["init=/bin/sh"]):
            self.assertFalse(ev.check_args(bad, True))
        original = ["BOOT_IMAGE=/boot/kernel", "ro", "root=UUID=example", "quiet", "splash"]
        self.assertTrue(ev.check_args(original, False))
        self.assertFalse(ev.check_args(original + ["iommu=off"], False))

    def test_clock_and_log_signals(self):
        def row(seconds, delta=0, text="", unit=None):
            return json.dumps({"__MONOTONIC_TIMESTAMP": str(seconds * 10**6),
                               "__REALTIME_TIMESTAMP": str((seconds + delta + 9999999) * 10**6),
                               "_TRANSPORT": "kernel" if unit is None else "journal",
                               "_SYSTEMD_UNIT": unit, "MESSAGE": text})
        self.assertEqual(ev.events([row(2), row(37)]), (False, 0, 0))
        self.assertEqual(ev.events([row(0), row(6, 25000), row(36, 26000),
                                    row(37, text="ntfs3(disk): ino=9300, Correct links count -> 2."),
                                    row(38, text="failed to start container", unit="docker.service")]),
                         (True, 1, 1))
        def buffered(time, source, transport="kernel"):
            return json.dumps(dict(json.loads(row(time)), _TRANSPORT=transport,
                                   _SOURCE_MONOTONIC_TIMESTAMP=source))
        self.assertEqual(ev.events([buffered(13, "0"), row(30)]), (False, 0, 0))
        self.assertEqual(ev.events([buffered(13, "0"), row(43, -3576)]), (True, 0, 0))
        for lines in ([], [row(180)], [row(13)], [buffered(13, "10000001")],
                      [buffered(13, "0", "journal")], [buffered(13, "-1")],
                      [buffered(180, "0")], [buffered(13, None)]):
            with self.assertRaises(ValueError):
                ev.events(lines)

    def test_usb_root_hub_and_driver_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "usb1"
            interface = parent / "1-0:1.0"
            interface.mkdir(parents=True)
            devices = root / "bus/usb/devices"
            devices.mkdir(parents=True)
            (devices / interface.name).symlink_to(interface)
            (interface / "driver").symlink_to(root)
            for key in ("idVendor", "idProduct"):
                (parent / key).write_text("0123")
            for key in ("bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol"):
                (interface / key).write_text("09")
            bound = ev.inventory("usb", root)
            self.assertEqual(bound["count"], 1)
            (interface / "driver").unlink()
            self.assertNotEqual(bound, ev.inventory("usb", root))
