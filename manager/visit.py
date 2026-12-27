"""Correlate a paired USB round trip with live Mint inventory, read-only."""
import hashlib
import os
import re
import resource
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from diagnostic.persistence import check_ext4
from manager.plan import MIB, count, linux_report, load, plan, require


def regular(path, size):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_size == size and path.resolve() == path,
            "unexpected diagnostic file")
    return path


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def extract(pool, path, length):
    # Use a userspace reader. Never attach the image or replay either journal.
    def limit():
        resource.setrlimit(resource.RLIMIT_FSIZE, (length + 1, length + 1))
    with path.open("xb") as out:
        subprocess.run(["ntfscat", pool, "/" + path.name], stdout=out,
                       timeout=90, check=True, preexec_fn=limit)
    return regular(path, length)


def reference(build):
    pool = regular(build / "UNSPLIT6/POOL.IMG", 512 * MIB)
    pair = regular(build / "UNSPLIT6/PAIR.ID", 32)
    with tempfile.TemporaryDirectory() as temp:
        stage = extract(pool, Path(temp) / "USBTEST", 33)
        require(stage.read_bytes() == pair.read_bytes() + b"A", "need a fresh check 06 build")
        root = extract(pool, Path(temp) / "desktop.ext4", 256 * MIB)
        return dict(pair_sha256=digest(pair), desktop_sha256=digest(root),
                    loader_sha256=digest(build / "EFI/BOOT/BOOTX64.EFI"))


def assessment(mint, win, now):
    installed = plan(mint, win)
    tag = mint.get("disk_sha256")
    require(isinstance(tag, str) and re.fullmatch("[a-f0-9]{64}", tag)
            and tag == win.get("disk_sha256"), "GPT identity mismatch")
    age = now - count(win.get("captured_utc"), "capture time", 1)
    require(-300 <= age <= 86400, "stale Windows report or clock mismatch")
    # A removable boot needs no space on the installed ESP. Preserve the
    # original verdict separately and never treat a report as permission.
    blockers = [b for b in installed["blockers"] if b != "insufficient_efi_space"]
    if win.get("dirty") is not False:
        blockers.append("clean_ntfs_unconfirmed")
    hardware = mint.get("hardware", {})
    if (hardware.get("secure_boot") != "off" or hardware.get("setup_mode") != "on"
            or win.get("secure_boot") is not False):
        blockers.append("firmware_state_changed_or_unknown")
    free = win["free"]
    return dict(schema="unsplit.visit.v1", mode="read-only", release_gate="preview_only",
                live_writes=False, migration_authorized=False, reclaim_authorized=False,
                firmware_changes=False, boot_medium="removable", installed_plan=installed,
                report_age_seconds=age, windows_free_bytes=free, blockers=blockers,
                estimated_remaining_bytes=free - installed["staging_estimate_bytes"],
                remaining_checks=["verified_backup_and_restore", "offline_volume_state",
                                  "offline_migration_rehearsal", "bounded_space_and_shutdown"])


def verify_pool(pool, pair, expected):
    with tempfile.TemporaryDirectory(prefix="unsplit-check-") as temp:
        folder = Path(temp)
        subprocess.run(["ntfs-3g.probe", "--readonly", pool], check=True, timeout=30)
        stage = extract(pool, folder / "USBTEST", 33)
        require(stage.read_bytes() == pair + b"C", "check 06 incomplete or mismatched")
        desktop = extract(pool, folder / "desktop.ext4", 256 * MIB)
        require(digest(desktop) == expected, "changed desktop image")
        extract(pool, folder / "root.ext4", 160 * MIB)
        check_ext4(folder, "desktop.ext4")
        check_ext4(folder)


def verify_visit(usb, ref):
    usb = usb.resolve(strict=True)
    require(os.path.ismount(usb) and os.statvfs(usb).f_flag & os.ST_RDONLY,
            "USB must already be mounted read-only")
    folder = usb / "UNSPLIT6"
    pair = regular(folder / "PAIR.ID", 32)
    tag = digest(pair)
    require(tag == ref["pair_sha256"] and digest(usb / "EFI/BOOT/BOOTX64.EFI") == ref["loader_sha256"]
            and digest(usb / "CHECK07.cmd") == ref["launcher_sha256"], "changed diagnostic media")
    win = load(folder / "WINDOWS.JSON")
    require(isinstance(win, dict) and win.get("pair_sha256") == tag, "wrong Windows report")
    result = assessment(linux_report(tag), win, int(time.time()))
    pool = regular(folder / "POOL.IMG", 512 * MIB)
    require(digest(pool) == win.get("pool_sha256"), "Windows and Mint read different USB images")
    verify_pool(pool, pair.read_bytes(), ref["desktop_sha256"])
    result.update(paired_media=True, pool_digest_matched=True, ext4_checks_passed=True,
                  check06_stage="C", gpt_identity_matched=True)
    return result
