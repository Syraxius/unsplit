"""Build a private USB loader for a single paired offline Mint trial."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile

if __package__:
    from .build import KERNEL_SHA, RELEASE
    from .verification_kit import install
else:
    from build import KERNEL_SHA, RELEASE
    from verification_kit import install

HERE = Path(__file__).resolve().parent
WINDOWS = HERE.parent / "windows"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def launcher(pair, disk, token, loader):
    for item in (pair, disk, token, loader):
        if not re.fullmatch("[a-f0-9]{64}", item):
            raise ValueError("bad pairing field")
    common = (WINDOWS / "Unsplit.ps1").read_text()
    common = common[common.index("Set-StrictMode"):common.index("if ($MyInvocation.InvocationName")]
    visit = (WINDOWS / "Visit.ps1").read_text()
    checks = visit[visit.index("$r['dirty']"):visit.index("$r['pool_sha256']")]
    source = (WINDOWS / "Trial08.ps1").read_text()
    if source.count("$r = Get-UnsplitReport $pair\n") != 1:
        raise ValueError("preflight insertion point missing")
    source = source.replace("$r = Get-UnsplitReport $pair\n", "$r = Get-UnsplitReport $pair\n" + checks)
    source = (common + f"\n$pair='{pair}'\n$diskHash='{disk}'\n$token='{token}'\n"
              f"$loader='{loader}'\n" + source)
    body = ""
    for line in source.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if '"' in line or "%" in line:
            raise ValueError("unsafe batch metacharacter")
        if body:
            body += " " if body.endswith(("{", ",")) else ";"
        body += line
    cmd = r'"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "' + body + '"'
    if len(cmd) > 7800:
        raise ValueError(f"command too long ({len(cmd)})")
    return "\r\n".join([
        "@echo off", "setlocal DisableDelayedExpansion", 'set "UnsplitDrive=%~d0"',
        r'cd /d "%SystemRoot%\System32" || exit /b 1',
        "echo UNSPLIT 08 - experimental, one computer only.",
        "echo Turns off Windows hibernation, hybrid sleep and Fast Startup.",
        "echo Booting this USB will write a 128 GiB sparse Mint image on C.",
        "echo The image contains private files and keys. NTFS damage can affect Windows.",
        "echo The original Mint partition stays in place. It cannot restore Windows.",
        r'"%SystemRoot%\System32\choice.exe" /C NY /M "Arm the USB and disable hibernation"',
        "if not errorlevel 2 exit /b 1", "if errorlevel 3 exit /b 1",
        cmd, "if errorlevel 1 (", "  echo STOP - Do not boot this USB. Photograph the error.",
        "  pause", "  exit /b 1", ")", "pause", "exit /b 0", "",
    ]).encode("ascii")


def build(kit, out, target, lab=False, *, existing_token=None, persistent_uuid_hash=None):
    persistent = persistent_uuid_hash is not None
    if persistent and (existing_token is None or not re.fullmatch("[a-f0-9]{64}", persistent_uuid_hash)):
        raise ValueError("persistent boot requires an existing paired image")
    if digest(kit / "kernel") != KERNEL_SHA:
        raise ValueError("unexpected Mint kernel")
    meta = json.loads((kit / "target.json").read_text())
    pair, layout = target["pair_sha256"], target["layout"]
    reuse_only = existing_token is not None
    token = existing_token if reuse_only else secrets.token_hex(32)
    if not reuse_only:
        before = target.get("before")
        if (not isinstance(before, dict) or before.get("release") != RELEASE or
                before.get("image") != KERNEL_SHA):
            raise ValueError("collect an original Mint boot observation for the pinned kernel")
    fields = (pair, layout, token) if reuse_only else (pair, layout, token, target["disk_sha256"])
    if not all(re.fullmatch("[a-f0-9]{64}", x) for x in fields):
        raise ValueError("invalid identity")
    out.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        root = tmp / "root"
        shutil.copytree(kit / "root", root)
        install(root, before=target.get("before"), persistent=persistent, reuse_only=reuse_only)
        if persistent and lab:
            timer = root / "unsplit-check.timer"
            timer.write_text(timer.read_text().replace("OnBootSec=125s", "OnBootSec=7s"))
        for folder in ("proc", "sys", "dev", "tmp", "run", "newroot", "src", "usb", "modules"):
            (root / folder).mkdir()
        names = []
        for module in meta["modules"]:
            if not re.fullmatch(r"modules/[\w-]+\.ko\.zst", module):
                raise ValueError(module)
            name = module.removesuffix(".zst")
            subprocess.run(["zstd", "-qd", kit / module, "-o", root / name], check=True)
            names.append("/" + name)
        (root / "load").write_text("\n".join(names) + "\n")
        (root / "kernel.sha256").write_text(KERNEL_SHA + "\n")
        (root / "profile").write_text(
            f"release={RELEASE}\npair={pair}\nlayout={layout}\ntoken={token}\nlab={int(lab)}\n"
            f"reuse_only={int(reuse_only)}\n")
        if persistent:
            with (root / "profile").open("a") as f:
                f.write(f"image_uuid_hash={persistent_uuid_hash}\n")
            shutil.copyfile(HERE / "internal-shutdown", root / "shutdown")
            (root / "shutdown").chmod(0o755)
        shutil.copyfile(HERE / ("internal-init" if persistent else "trial-init"), root / "init")
        (root / "init").chmod(0o755)
        subprocess.run(["bash", "-eo", "pipefail", "-c",
                        "find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 | zstd -q -5 -o ../initrd"],
                       cwd=root, check=True)
        cmdline = ("ro noresume rdinit=/init efi=noruntime systemd.gpt_auto=no fstab=no "
                   "systemd.swap=no systemd.mask=systemd-hibernate.service "
                   "systemd.mask=udisks2.service quiet loglevel=3 panic=0 "
                   "unsplit.trial=08 console=tty0")
        if persistent:
            cmdline = cmdline.replace("unsplit.trial=08", "unsplit.trial=09")
            for unit in ("sleep.target", "hibernate.target", "suspend.target", "hybrid-sleep.target",
                         "suspend-then-hibernate.target", "fstrim.timer", "casper-md5check.service",
                         "apt-daily-upgrade.timer", "apt-daily-upgrade.service", "fwupd.service"):
                cmdline += " systemd.mask=" + unit
        if lab:
            # Include kernel warnings in the serial log checked by both VM labs.
            cmdline = cmdline.replace("loglevel=3", "loglevel=5") + " console=ttyS0,115200"
        elif persistent:
            cmdline += " splash"
        efi = out / "BOOTX64.EFI"
        subprocess.run(["ukify", "build", "--config=/dev/null", "--no-sign-kernel",
                        "--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub",
                        "--linux", kit / "kernel", "--initrd", tmp / "initrd", "--uname", RELEASE,
                        "--cmdline", cmdline, "--os-release", "ID=unsplit\nNAME=Unsplit\n",
                        "--output", efi], check=True)
        files = [efi]
        if not reuse_only:
            prep = out / "PREP08.cmd"
            prep.write_bytes(launcher(pair, target["disk_sha256"], token, digest(efi)))
            files.append(prep)
        (out / "SHA256SUMS").write_text("".join(
            f"{digest(item)}  {item.name}\n" for item in files))
    return token


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    meta = json.loads((args.kit / "target.json").read_text())
    ref = json.loads(args.reference.read_text())
    report = json.loads(args.report.read_text())
    if (meta["pair_sha256"] != ref["pair_sha256"] or report["pair_sha256"] != ref["pair_sha256"]
            or report["disk_sha256"] != meta["disk_sha256"] or report["bytes"] != 1024209543168
            or report["os"] != 2 or report["healthy"] is not True or report["dirty"] is not False
            or report["encryption"] != "decrypted" or report["secure_boot"] is not False):
        raise SystemExit("check 07 and target do not agree")
    build(args.kit.resolve(), args.out.resolve(), meta)
