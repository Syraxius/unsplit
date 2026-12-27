"""Exercise the initramfs probe without mounting an NTFS volume."""
from itertools import product
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "diagnostic/trial-hibernation.c"


class HibernationProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.binary = Path(work.name) / "probe"
        cc = [os.environ.get("CC", "cc"), "-static", "-Wall", "-Wextra", "-Werror", SOURCE]
        subprocess.run([*cc, "-o", cls.binary], check=True)
        # Trace the actual lookups and simulate a read error on the final one.
        cls.instrumented = Path(work.name) / "instrumented"
        subprocess.run([*cc, "-Wl,--wrap=fstatat", "-x", "c", "-", "-o", cls.instrumented],
                       check=True, text=True, input=r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
int __wrap_fstatat(int dir, const char *name, struct stat *st, int flags) {
    if (dir == AT_FDCWD || !st || flags != (AT_SYMLINK_NOFOLLOW | AT_NO_AUTOMOUNT))
        abort();
    puts(name);
    errno = (getenv("FAIL_LAST") && !strcmp(name, "HIBERFIL.SYS")) ? EIO : ENOENT;
    return -1;
}
""")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def probe(self, expected, *, root=None, trace=False, fail=False):
        result = subprocess.run([self.instrumented if trace else self.binary, root or self.root],
                                env={"FAIL_LAST": "1"} if fail else {}, timeout=5,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result

    def test_searches_only_exact_ascii_spellings(self):
        choices = [(c.lower(), c.upper()) if c.isalpha() else (c,) for c in "hiberfil.sys"]
        expected = {"".join(chars) for chars in product(*choices)}
        names = self.probe(0, trace=True).stdout.splitlines()
        self.assertEqual(names[0], "hiberfil.sys")
        self.assertEqual(len(names), 2048)
        self.assertEqual(set(names), expected)

    def test_unrelated_names(self):
        (self.root / "Documents and Settings").symlink_to("missing")
        for name in ("hiberfilXsys", "hiberfil.sys.old", "file\nhiberfil.sys"):
            (self.root / name).touch()
        self.probe(0)

    def test_block_any_matching_entry_even_dangling(self):
        for name in ("hiberfil.sys", "HibERfIL.sYs", "HIBERFIL.SYS"):
            path = self.root / name
            path.touch()
            self.assertIn("Hibernation file present", self.probe(1).stderr)
            path.unlink()
        (self.root / "HIBERFIL.SYS").symlink_to("absent")
        self.probe(1)
        (self.root / "HIBERFIL.SYS").unlink()
        (self.root / "HIBERFIL.SYS").mkdir()
        self.probe(1)

    def test_uncertainty_blocks_boot(self):
        bad = self.root / "invalid"
        self.probe(2, root=bad)
        bad.touch()
        self.probe(2, root=bad)
        bad.unlink()
        bad.symlink_to(self.root)
        self.probe(2, root=bad)
        self.assertIn("Cannot exclude", self.probe(2, trace=True, fail=True).stderr)
