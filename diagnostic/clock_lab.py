"""Compare startup time with Mint's systemd in offline, disposable trial 08 VMs."""
from datetime import datetime, timezone
import json
import os
import shutil
import tempfile

import trial_lab as lab


def compare(zone, month, minutes):
    # Use one fixed future instant for the pair to avoid the systemd build epoch floor.
    instant = int(datetime(2030, month, 15, 12, tzinfo=timezone.utc).timestamp())
    clock = lab.Clock(zone, hardware=minutes, local=minutes, instant=instant)
    token, lab.offset = lab.fixture(clock=clock)
    lab.reset_windows()
    lab.arm(token, clock=clock)
    label = f"{zone} month {month} ({minutes:+} min)"
    good = "PASS 08 - copied root running"
    lab.boot(label + " early adjustment", good, True, clock)
    lab.boot(label + " systemd alone", good, clock=clock)

    # Both boots used the same EFI file. Now remove the source's zone data.
    # No part of the freshly reset virtual disk or USB may be written.
    lab.reset_windows()
    lab.run("debugfs", "-w", "-R", "rm /etc/localtime", "mint")
    part = json.loads(lab.run("sfdisk", "-J", "disk"))["partitiontable"]["partitions"][4]
    with open("disk", "r+b") as disk, open("mint", "rb") as mint:
        disk.seek(part["start"] * 512)
        shutil.copyfileobj(mint, disk)
    lab.boot(label + " invalid policy", "Cannot initialize time from original Mint. No writes.",
             clock=clock)


if __name__ == "__main__":
    if not (lab.SYSTEM / "usr/lib/systemd/systemd").exists():
        raise SystemExit("systemd test fixture required")
    for month, minutes in ((1, -300), (7, -240)):
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            compare("America/New_York", month, minutes)
