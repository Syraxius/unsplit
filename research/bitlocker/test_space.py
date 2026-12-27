import contextlib
import io
import unittest

from lab import check_space

GOOD = """BUDGET ntfs=500000 ext4=237856 margin=262144
SPACE ntfs=500000,467232,500000 sectors=102400,167936,102400
"""


class SharedSpace(unittest.TestCase):
    def test_independent_counters_are_both_required(self):
        with contextlib.redirect_stdout(io.StringIO()):
            check_space(GOOD)
        for old, new in (("237856", "250000"), ("262144", "1"),
                         ("467232", "470000"), (",500000 ", ",467232 "),
                         ("167936", "163000"), (",102400\n", ",167936\n"),
                         ("SPACE", "SAMPLE"), ("BUDGET", "CAPACITY")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_space(GOOD.replace(old, new))

    def test_cannot_combine_boot_receipts(self):
        with self.assertRaises(ValueError):
            check_space(GOOD + GOOD)
