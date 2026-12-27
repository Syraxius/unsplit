"""Rebuild the source ZIP and execute its fast checks in a clean private directory."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

import release


def verify():
    with tempfile.TemporaryDirectory(prefix="unsplit-verify-") as work:
        root = Path(work).resolve()
        package = release.build(root)
        expected = hashlib.sha256(package.read_bytes()).hexdigest()
        if Path(str(package) + ".sha256").read_text() != f"{expected}  {package.name}\n":
            raise ValueError("incorrect checksum file")
        with ZipFile(package) as z:
            directory = package.stem
            if z.namelist() != [directory + "/" + p for p in release.manifest()] or z.testzip():
                raise ValueError("archive contents do not match manifest")
            for info in z.infolist():
                file = Path(z.extract(info, root))
                mode = info.external_attr >> 16
                if mode not in (0o100644, 0o100755):
                    raise ValueError("unexpected file mode")
                file.chmod(mode & 0o777)
        src = root / directory
        for cmd in (["./check.sh"], [sys.executable, "-B", "release.py"]):
            subprocess.run(cmd, check=True, cwd=src)
        rebuilt = src / "dist" / package.name
        if rebuilt.read_bytes() != package.read_bytes():
            raise ValueError("rebuild differs")
        print("PASS extracted tests and byte-identical rebuild", expected)


if __name__ == "__main__":
    verify()
