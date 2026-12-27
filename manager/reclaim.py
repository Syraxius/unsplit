"""Exercise a seven-partition migration on regular files in a fresh directory only."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import uuid

from manager.plan import DATA, ESP, LINUX, MIB, MSR, RECOVERY, require

# Sizes are deliberately small. The recovery partition contains a sentinel, not WinRE.
LAYOUT = ((ESP, 16), (MSR, 16), (DATA, 128), (RECOVERY, 32), (LINUX, 96),
          (DATA, 32), (RECOVERY, 16))
SECTOR = 512


def execute(*cmd, text=None):
    process = subprocess.run(cmd, input=text, text=True, capture_output=True, env=dict(os.environ, LC_ALL="C"))
    if process.returncode:
        raise ValueError(f"{cmd[0]} failed: {process.stderr[-250:]}")
    return process.stdout


def blank(path, size):
    with path.open("xb") as stream:
        stream.truncate(size)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def create_layout(*, tail_gap_mib=0):
    require(type(tail_gap_mib) is int and 0 <= tail_gap_mib <= 2048, "invalid test gap")
    pos = 2048
    layout = {}
    for i, (kind, length) in enumerate(LAYOUT, 1):
        if i == 6:
            pos += tail_gap_mib * 2048
        layout[i] = (pos, length * 2048, kind, str(uuid.uuid4()))
        pos += length * 2048
    return layout


def relocated(original, *, tail_gap_mib=0):
    # Only the synthetic fixture can opt in to an explicitly measured gap.
    # Never allocate that space to NTFS or shift either OEM stand-in.
    require(type(tail_gap_mib) is int and 0 <= tail_gap_mib <= 2048, "invalid test gap")
    require(set(original) == set(range(1, 8)), "unexpected partition set")
    require([original[i][2] for i in range(1, 8)] == [k for k, _ in LAYOUT],
            "refuse unexpected partition types")
    for i in range(1, 7):
        expected = tail_gap_mib * 2048 if i == 5 else 0
        require(original[i+1][0] - original[i][0] - original[i][1] == expected,
                "refuse unexpected gaps or overlap")
    new = dict(original)
    start, length, kind, uid = original[3]
    moved = original[5][1]
    new[3] = (start, length + moved, kind, uid)
    new[4] = (original[4][0] + moved, *original[4][1:])
    del new[5]
    return new


def assemble(path, guid, layout, payloads, *, canaries=()):
    end = layout[7][0] + layout[7][1] + 2048
    blank(path, end * SECTOR)
    header = f"label: gpt\nlabel-id: {guid}\nunit: sectors\n"
    for n, (start, length, kind, identity) in layout.items():
        header += f"{n} : start={start}, size={length}, type={kind}, uuid={identity}\n"
    execute("sfdisk", "--no-reread", "--no-tell-kernel", "--wipe", "never",
            "--wipe-partitions", "never", path, text=header)
    with path.open("r+b") as disk:
        for offset, data in canaries:
            disk.seek(offset)
            disk.write(data)
        for n, (start, length, _, _) in layout.items():
            payload = payloads[n]
            require(payload.stat().st_size == length * SECTOR, "payload size mismatch")
            disk.seek(start * SECTOR)
            with payload.open("rb") as data:
                while buf := data.read(MIB):
                    disk.write(buf)
        disk.flush()
        os.fsync(disk.fileno())
    execute("sfdisk", "--verify", path)
    table = json.loads(execute("sfdisk", "--json", path))["partitiontable"]
    actual = [(p["start"], p["size"], p["type"].lower(), p["uuid"].lower())
              for p in table["partitions"]]
    require(table["id"].lower() == guid and actual == list(layout.values()),
            "partition identities or ranges changed")
    with path.open("rb") as disk:
        for offset, data in canaries:
            disk.seek(offset)
            require(disk.read(len(data)) == data, "gap sentinel overwritten")
        for n, (start, length, _, _) in layout.items():
            disk.seek(start * SECTOR)
            check = hashlib.sha256()
            for _ in range(length // 2048):
                check.update(disk.read(MIB))
            require(check.hexdigest() == digest(payloads[n]), "payload mismatch")


def check_copy(host, original, name):
    """Extract the entire nested ext4 file without mounting either filesystem."""
    copy = Path(name + ".ext4")
    with copy.open("xb") as out:
        subprocess.run(["ntfscat", "-f", host, "/mint.ext4"], stdout=out, check=True)
    require(digest(copy) == digest(original), "nested image changed")
    execute("e2fsck", "-fn", copy)
    execute("debugfs", "-R", "dump /home-check " + name, copy)
    require(digest(Path(name)) == digest(Path("mint/home-check")), "nested file changed")


def rehearsal(*, tail_gap_mib=0):
    require(os.geteuid() != 0, "use an ordinary account")
    with tempfile.TemporaryDirectory(prefix="unsplit-reclaim-") as work, contextlib.chdir(work):
        original = create_layout(tail_gap_mib=tail_gap_mib)
        canaries = []
        if tail_gap_mib:
            end = original[6][0] * SECTOR
            canaries = [(end - tail_gap_mib * MIB, os.urandom(4096)),
                        (end - 4096, os.urandom(4096))]
        guid = str(uuid.uuid4())
        payloads = {}
        marker = Path("check.txt")
        marker.write_text("synthetic-windows-data")
        for n, (_, length, _, _) in original.items():
            file = Path(f"part-{n}.raw")
            payloads[n] = file
            blank(file, length * SECTOR)
            if n in (3, 4):
                execute("mkntfs", "-F", "-Q", "-s", "512", "-p", str(original[n][0]),
                        "-L", "OS" if n == 3 else "RECOVERY", file)
                execute("ntfscp", file, marker, "/check.txt")
            elif n == 5:
                Path("mint").mkdir()
                Path("mint/home-check").write_bytes(os.urandom(4096))
                execute("mke2fs", "-F", "-t", "ext4", "-d", "mint", file)
                execute("e2fsck", "-fn", file)
            else:
                with file.open("r+b") as data:
                    data.write(os.urandom(4096))
        before = Path("before.raw")
        assemble(before, guid, original, payloads, canaries=canaries)
        execute("cp", "--sparse=always", before, "backup.raw")
        backup = digest(Path("backup.raw"))
        require(backup == digest(before), "backup mismatch")
        larger = Path("extended.raw")
        execute("cp", "--sparse=always", payloads[3], larger)
        # The reference disk and rollback copy remain unchanged throughout.
        # Copy the small synthetic source in full, then prove it survived growth.
        execute("ntfscp", larger, payloads[5], "/mint.ext4")
        check_copy(larger, payloads[5], "staged")
        updated = relocated(original, tail_gap_mib=tail_gap_mib)
        with larger.open("r+b") as stream:
            stream.truncate(updated[3][1] * SECTOR)
        execute("ntfsresize", "--force", "--no-action", larger)
        execute("ntfsresize", "--force", larger)
        check_copy(larger, payloads[5], "expanded")
        require(execute("ntfscat", "-f", larger, "/check.txt") == marker.read_text(),
                "NTFS sentinel changed")
        with larger.open("rb") as stream:
            stream.seek(40)
            sectors = int.from_bytes(stream.read(8), "little")
        require(updated[3][1] - 2048 <= sectors <= updated[3][1], "NTFS did not grow")
        # Rebuild a synthetic recovery volume with the new partition offset.
        replacement = Path("recovery.raw")
        blank(replacement, updated[4][1] * SECTOR)
        execute("mkntfs", "-F", "-Q", "-s", "512", "-p", str(updated[4][0]),
                "-L", "RECOVERY", replacement)
        marker.write_text(execute("ntfscat", payloads[4], "/check.txt"))
        execute("ntfscp", replacement, marker, "/check.txt")
        require(execute("ntfscat", replacement, "/check.txt") == "synthetic-windows-data",
                "recovery sentinel mismatch")
        assemble(Path("after.raw"), guid, updated, {**payloads, 3: larger, 4: replacement},
                 canaries=canaries)
        require(digest(before) == digest(Path("backup.raw")) == backup, "source or backup changed")
        # Restore onto a disposable partial copy. Validate the entire original GPT,
        # partition payloads and the Mint file, even though p5 vanished from after.raw.
        restore = Path("interrupted.raw")
        with Path("after.raw").open("rb") as src, restore.open("xb") as out:
            out.write(src.read(3 * MIB))
        require(digest(restore) != backup, "unexpected interrupted image")
        execute("cp", "--sparse=always", "backup.raw", restore)
        require(digest(restore) == backup, "restore mismatch")
        execute("sfdisk", "--verify", restore)
        with restore.open("rb") as disk, Path("mint-check.raw").open("xb") as vol:
            disk.seek(original[5][0] * SECTOR)
            for _ in range(original[5][1] * SECTOR // MIB):
                vol.write(disk.read(MIB))
        execute("e2fsck", "-fn", "mint-check.raw")
        execute("debugfs", "-R", "dump /home-check restored-sample", "mint-check.raw")
        require(digest(Path("restored-sample")) == digest(Path("mint/home-check")),
                "Mint file was not restored")
        return dict(fixture="regular files", extended_mib=original[5][1] // 2048,
                    preserved=[1, 2, 6, 7], tail_gap_mib=tail_gap_mib,
                    nested_ext4_before_and_after_growth="passed",
                    full_restore="passed", mint_file="passed",
                    gpt="verified", ntfs_sentinel="passed", recovery_sentinel="passed",
                    winre="untested", hardware="untested")
