"""Optional fixed-map WinPE boot on a private clone with a firmware GPT."""
import errno
import os
from pathlib import Path
import shutil
import struct
import subprocess
from zlib import crc32

from build import HERE
from fixture import GUARD, LAST, SECTOR, SIZE, gpt, guards, require
import media


def copy_region(src, dst, start, base, size):
    """Transfer allocated ranges of a sparse file, preserving untouched holes."""
    pos = start
    while pos < start + size:
        try:
            pos = os.lseek(src, pos, os.SEEK_DATA)
        except OSError as exc:
            if exc.errno == errno.ENXIO:
                break
            raise
        if pos >= start + size:
            break
        stop = min(start + size, os.lseek(src, pos, os.SEEK_HOLE))
        while pos < stop:
            n = min(stop - pos, 1024**2)
            data = os.pread(src, n, pos)
            require(len(data) == n and os.pwrite(dst, data, pos - start + base) == n,
                    "short sparse copy")
            pos += n


def ntfs_region(disk):
    _, entries = gpt(disk)
    first, last = struct.unpack_from("<QQ", entries, 2 * 128 + 32)
    offset = GUARD + first * SECTOR
    length = (last - first + 1) * SECTOR
    return offset, length


def extract_volume(disk):
    offset, length = ntfs_region(disk)
    with disk.open("rb") as src, open("ntfs.img", "xb") as dst:
        dst.truncate(length)
        copy_region(src.fileno(), dst.fileno(), offset, 0, length)


def install_pe(disk):
    """Apply the filtered Setup image directly to the existing NTFS partition."""
    offset, length = ntfs_region(disk)
    shutil.copyfile("blank/sources/boot.wim", "flat.wim")
    Path("flat.cmd").write_text((HERE / "flat.cmd").read_text(), newline="\r\n")
    media.run("wimupdate", "flat.wim", "2",
              script="add flat.cmd /Windows/System32/startlab.cmd\n")
    extract_volume(disk)
    media.run("wimapply", "flat.wim", "2", "ntfs.img")
    with open("ntfs.img", "rb") as src, disk.open("r+b") as dst:
        copy_region(src.fileno(), dst.fileno(), 0, offset, length)
    Path("ntfs.img").unlink()
    guards(disk)


def read_report(disk):
    extract_volume(disk)
    proof = subprocess.check_output(["ntfscat", "ntfs.img", "/FIRST.TXT"], text=True)
    print(proof)
    for line in ("UNSPLIT-WINPE-MARKER", "PASS readback", "UNSPLIT-FLAT-OK"):
        require(line in proof.splitlines(), f"missing NTFS evidence {line}")


def mirror(disk):
    """Give stock UEFI physical LBAs with the same partition and disk GUIDs.
    Both tables become stale relative to each other if partition boundaries move.
    """
    guards(disk)
    guid, entries = gpt(disk)
    shifted = bytearray(entries)
    offset = GUARD // SECTOR
    end = LAST + 2 * offset
    for i in range(3):
        field = 128 * i + 32
        start, stop = struct.unpack_from("<QQ", entries, field)
        struct.pack_into("<QQ", shifted, field, start + offset, stop + offset)

    def header(sector, alt, array):
        h = bytearray(SECTOR)
        struct.pack_into("<8sIIIIQQQQ16sQIII", h, 0, b"EFI PART", 0x10000, 92,
                         0, 0, sector, alt, 34, end - 33, guid, array, 128, 128, crc32(shifted))
        struct.pack_into("<I", h, 16, crc32(h[:92]))
        return h

    with disk.open("r+b") as f:
        f.seek(GUARD)
        mbr = bytearray(f.read(SECTOR))
        struct.pack_into("<I", mbr, 458, end)
        f.seek(0)
        f.write(mbr + header(1, end, 2) + shifted)
        f.seek((end - 32) * SECTOR)
        f.write(shifted + header(end, 1, end - 32))


def edges(disk):
    with disk.open("rb") as f:
        left = f.read(GUARD)
        f.seek(GUARD + SIZE)
        return left, f.read(GUARD)


def experiment(source, boot):
    disk = Path("flat.raw")
    subprocess.run(["cp", "--sparse=always", source, disk], check=True)
    install_pe(disk)
    boot("prepare", disk, media.usb("prepare"))
    layout = gpt(disk)
    mirror(disk)
    expected = edges(disk)
    Path("flat").mkdir()
    try:
        boot("flat", disk, None)
    finally:
        require(expected == edges(disk), "firmware GPT or guard bytes changed")
        require(layout == gpt(disk), "inner partitions changed")
    read_report(disk)
    print("PASS direct UEFI boot of WinPE from shifted NTFS")
