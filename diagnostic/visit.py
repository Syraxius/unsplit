"""Build a private, self-contained Windows collector for a check 06 USB."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def launcher(pair_hash):
    if not re.fullmatch(r"[0-9a-f]{64}", pair_hash):
        raise ValueError("invalid pairing digest")
    source = (ROOT / "windows/Unsplit.ps1").read_text(encoding="utf-8")
    source = source[source.index("Set-StrictMode"):source.index("if ($MyInvocation.InvocationName")]
    source += f"$pair = '{pair_hash}'\n" + (ROOT / "windows/Visit.ps1").read_text(encoding="utf-8")
    # Fixed inline PowerShell for stock Windows 5.1. No encoded commands,
    # policy changes, dynamic evaluation, downloads or user-supplied paths.
    body = ""
    for line in source.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if any(c in line for c in '"%'):
            raise ValueError("unsafe batch metacharacter")
        if body:
            body += " " if body.endswith(("{", ",")) else "; "
        body += line
    cmd = r'"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "' + body + '"'
    if len(cmd) > 7800:
        raise ValueError("collector too long for cmd.exe")
    return ("\r\n".join([
        "@echo off", "setlocal DisableDelayedExpansion", 'set "UnsplitDrive=%~d0"',
        r'cd /d "%SystemRoot%\System32" || exit /b 1',
        "echo UNSPLIT 07 - Windows assessment. Saves a new report on the paired USB only.",
        cmd, "if errorlevel 1 (", "  echo STOP - Photograph this window and return to Mint.",
        "  pause", "  exit /b 1", ")", "pause", "exit /b 0", ""
    ])).encode("ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="local check 06 build directory")
    args = parser.parse_args()
    os.umask(0o077)
    sys.path.insert(0, str(ROOT))
    from manager.visit import reference
    build = args.build.resolve(strict=True)
    ref = reference(build)
    data = launcher(ref["pair_sha256"])
    ref["launcher_sha256"] = hashlib.sha256(data).hexdigest()
    with (build / "CHECK07.cmd").open("xb") as out:
        out.write(data)
    with (build / "visit-reference.json").open("x") as out:
        json.dump(ref, out)
    print(ref["launcher_sha256"], " CHECK07.cmd")
