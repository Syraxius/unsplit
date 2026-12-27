"""Prepare a private companion to the paired Mint initramfs-tools image."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def records(data):
    """Yield boundaries of uncompressed early archives, including 512-byte padding."""
    offset = 0
    while data[offset:offset+6] == b"070701":
        start = offset
        while True:
            if data[offset:offset+6] != b"070701":
                raise ValueError("invalid early archive")
            length = int(data[offset+54:offset+62], 16)
            size = int(data[offset+94:offset+102], 16)
            name = data[offset+110:offset+110+size]
            offset = (((offset+110+size+3) & ~3) + length + 3) & ~3
            if name == b"TRAILER!!!\0":
                break
        offset = (offset+511) & ~511
        yield start, offset


def handoff(script):
    # Reject unknown startup implementations rather than guessing hook points.
    for prefix in ("mount -t sysfs ", "mount -t proc ", "mount -t devtmpfs ", "mount -t tmpfs ",
                   "mkdir -m 0700 /run/initramfs"):
        script, count = re.subn("^"+re.escape(prefix)+".*$", "", script, flags=re.M)
        if count != 1:
            raise ValueError("unknown early mount")
    for line in ("run_scripts /scripts/init-top", "run_scripts /scripts/init-premount",
                 "run_scripts /scripts/init-bottom", "exec run-init ", "export rootmnt=/root"):
        if script.count(line) != 1:
            raise ValueError("unsupported initramfs-tools script")
    start = script.index("# Always load local and nfs")
    end = script.index("\nlocal_bottom\n", start) + len("\nlocal_bottom\n")
    if "\nmountroot\n" not in script[start:end]:
        raise ValueError("missing mountroot")
    return script[:start] + '''ROOT=$(cat /run/initramfs/device)
grep -q "^$ROOT $rootmnt ext4 rw," /proc/mounts || panic "Missing paired root"
log_end_msg
echo 'Mint initramfs-tools device discovery complete' >/run/unsplit-mint-start
''' + script[end:]


def install(root, archive):
    data = archive.read_bytes()
    early = list(records(data))
    offset = early[-1][1] if early else 0
    if data[offset:offset+4] != bytes.fromhex("28b52ffd") or len(data) > 384*1024**2:
        raise ValueError("expected a supported zstd Mint initramfs")
    with tempfile.TemporaryDirectory() as work:
        dest = Path(work) / "archive"
        subprocess.run(["unmkinitramfs", archive, dest], check=True)
        script = (dest / "main/init" if (dest / "main/init").exists() else dest / "init").read_bytes()
        adapted = handoff(script.decode())
    # Only the derived init script, metadata and a pinned hash enter the UKI.
    # Early records preceding firmware are microcode for the running kernel.
    start = early[-1][0] if early and b"kernel/x86/microcode" not in data[early[-1][0]:early[-1][1]] else offset
    (root / "mint-profile").write_text(
        f"mint_hash={hashlib.sha256(data).hexdigest()}\nscript_hash={hashlib.sha256(script).hexdigest()}\n"
        f"early_start={start//512}\nearly_blocks={(offset-start)//512}\nmain_start={offset+1}\n")
    (root / "mint-handoff").write_text(adapted)
    subprocess.run(["sh","-n",root/"mint-handoff"],check=True)
    shutil.copy2(HERE / "mint-start", root / "mint-start")
    for exe in ("cpio","zstd"):
        tool = shutil.which(exe)
        shutil.copy2(tool, root/"bin"/exe)
        for lib in re.findall(r"(/\S+)\s+\(0x",subprocess.check_output(["ldd",tool],text=True)):
            target=root/Path(lib).relative_to("/")
            if not target.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(lib,target)
