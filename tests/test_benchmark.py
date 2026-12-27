import copy
from pathlib import Path
import tempfile
import unittest

from qualification.benchmark import compare, measure, MIB


class Workloads(unittest.TestCase):
    def test_checked_file_and_cleanup(self):
        with tempfile.TemporaryDirectory() as path:
            workspace = Path(path).resolve()
            sentinel = workspace / "work"
            sentinel.write_bytes(b"preserve")
            result = measure(workspace, "native", size=MIB)
            self.assertTrue(result["verified"])
            self.assertEqual(list(workspace.iterdir()), [sentinel])
            self.assertEqual(sentinel.read_bytes(), b"preserve")
            self.assertEqual(len(result["nanoseconds"]), 4)

    def test_ratios_and_refusal(self):
        native = dict(side="native", schema="unsplit.buffered.v1", buffered=True, verified=True,
                      bytes=32 * MIB, os="nt",
                      nanoseconds={f"{mode}_{op}": [100] * 5 for mode in ("sequential", "random")
                                   for op in ("write", "read")})
        trial = copy.deepcopy(native)
        trial["side"] = "unsplit"
        trial["nanoseconds"]["random_read"] = [200] * 5
        result = compare(native, trial)
        self.assertEqual(result["workloads"]["random_read"]["median_ratio"], .5)
        self.assertFalse(result["production_qualification"])
        for bad in ({"side": "native"}, {"os": "posix"}, {"bytes": 1}, {"verified": False}):
            with self.assertRaises(ValueError):
                compare(native, {**trial, **bad})
        for value in (False, float("nan"), 0, -1):
            trial["nanoseconds"]["random_read"][0] = value
            with self.assertRaises(ValueError):
                compare(native, trial)
