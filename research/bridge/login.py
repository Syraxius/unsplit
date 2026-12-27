#!/usr/bin/python3
"""Cinnamon and GNOME autostart check for a throwaway, networkless, unprivileged session."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if os.getuid() == 0 or "UNSPLIT-AUTH-LAB" not in Path("/sys/block/sda/device/model").read_text():
    raise SystemExit(1)
home = Path.home()
mint = Path("/etc/linuxmint/info").is_file()
if mint:
    subprocess.run(["sha256sum", "-c", "before-migration.sha256"], cwd=home, check=True)
    original = home / "before-migration"
    if (not original.samefile(home / "hard-link") or not (home / "symbolic-link").is_symlink() or
            (home / "sparse-example").stat().st_blocks > 16 or original.stat().st_mode & 0o777 != 0o600):
        raise SystemExit("migration metadata check failed")
for attempt in range(60):
    result = subprocess.check_output(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
                                      "--object-path", "/org/freedesktop/DBus",
                                      "--method", "org.freedesktop.DBus.NameHasOwner",
                                      "org.Cinnamon" if mint else "org.gnome.Shell"], text=True)
    if "true" in result:
        break
    time.sleep(1)
else:
    raise SystemExit("GNOME Shell did not start")
app = subprocess.Popen(["gnome-calculator"])
sample = home / "unsplit-sample"
directory = home / "unsplit-test"
kit = [sys.executable, "-IB", "/usr/local/bin/unsplit-qualify.py"]
if not directory.exists():
    for action in ("prepare", "test"):
        subprocess.run([*kit, action, directory], check=True, stdout=subprocess.DEVNULL)
report = json.loads(subprocess.check_output([*kit, "report", directory]))
if (report["integrity"] != "passed" or report["sample_bytes"] != 32 * 1024**2 or
        report["kernel_session"] not in ("same", "changed")):
    raise SystemExit("scratch file test failed")
if not sample.exists():
    with sample.open("xb") as handle:
        handle.write(os.urandom(1024 * 1024))
        handle.flush()
        os.fsync(handle.fileno())
time.sleep(4)
if app.poll() is None and sample.stat().st_size == 1024 * 1024:
    (Path(os.environ["XDG_RUNTIME_DIR"]) / "kit-check").write_text(report["kernel_session"])
    (Path(os.environ["XDG_RUNTIME_DIR"]) / "desktop-check").write_text(
        hashlib.sha256(sample.read_bytes()).hexdigest())
