"""Independent, little-endian checks on the guest's disposable whole disk."""
import struct
from uuid import UUID
from zlib import crc32

SECTOR = 512
GUARD = 16 * 1024**2
SIZE = 80 * 1024**3
LAST = SIZE // SECTOR - 1
TYPES = (
    UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b"),  # EFI system
    UUID("e3c9e316-0b5c-4db8-817d-f92df00215ae"),  # MSR
    UUID("ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"),  # basic data
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def create(path):
    # Exclusive creation, even when the caller supplies an existing symlink.
    with path.open("xb") as f:
        f.write(b"\x5a" * GUARD)
        f.seek(GUARD + SIZE)
        f.write(b"\xa5" * GUARD)


def guards(path):
    require(path.stat().st_size == SIZE + 2 * GUARD, "wrong backing size")
    with path.open("rb") as f:
        require(f.read(GUARD) == b"\x5a" * GUARD, "prefix changed")
        f.seek(-GUARD, 2)
        require(f.read(GUARD) == b"\xa5" * GUARD, "suffix changed")
    print("PASS both 16 MiB guard regions byte for byte")


def gpt(path):
    with path.open("rb") as f:
        def read(lba, size=SECTOR):
            f.seek(GUARD + lba * SECTOR)
            data = f.read(size)
            require(len(data) == size, "short read")
            return data

        def table(lba):
            h = bytearray(read(lba))
            require(h[:8] == b"EFI PART", f"missing GPT at logical sector {lba}")
            version, size, checksum = struct.unpack_from("<III", h, 8)
            require(version == 0x10000 and size == 92, "unexpected GPT header")
            h[16:20] = bytes(4)
            require(crc32(h[:size]) == checksum, "GPT header CRC")
            here, other, first, last, guid, start, count, stride, checksum = (
                struct.unpack_from("<QQQQ16sQIII", h, 24))
            require(here == lba and other == LAST + 1 - lba, "GPT locations")
            require(34 <= first < last <= LAST - 33, "GPT usable range")
            require((count, stride) == (128, 128), "unexpected GPT dimensions")
            require(start == (2 if lba == 1 else LAST - 32), "GPT array location")
            entries = read(start, count * stride)
            require(crc32(entries) == checksum, "GPT array CRC")
            return guid, first, last, entries

        mbr = read(0)
        require(mbr[450] == 0xee and mbr[510:] == b"\x55\xaa", "protective MBR")
        primary = table(1)
        require(primary == table(LAST), "primary/backup GPT disagree")
        guid, first, last, entries = primary
        require(not any(entries[384:]), "unexpected extra partitions")
        for i, expected in enumerate(TYPES):
            kind, start, end = struct.unpack_from("<16s16xQQ", entries, i * 128)
            require(UUID(bytes_le=kind) == expected, f"wrong partition {i + 1}")
            require(first <= start <= end <= last, "overlap or out of bounds")
            first = end + 1
            if i == 0:
                require(read(start)[82:90] == b"FAT32   ", "missing FAT32")
            if i == 2:
                require(read(start)[3:11] == b"NTFS    ", "missing NTFS")
        print(f"PASS GPT headers and arrays at physical header sectors "
              f"{GUARD // SECTOR + 1} and {GUARD // SECTOR + LAST}, FAT32/MSR/NTFS")
        return guid, entries
