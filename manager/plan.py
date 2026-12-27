"""Privacy-preserving preflight. A report is never authorization to change a disk."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import UUID

from qualification.qualify import inventory, require

MIB = 1024 ** 2
GIB = 1024 ** 3
ESP = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
MSR = "e3c9e316-0b5c-4db8-817d-f92df00215ae"
DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
RECOVERY = "de94bba4-06d1-4d40-a16a-bfd50179d6ac"
LINUX = "0fc63daf-8483-4772-8e79-3d69d8477de4"
SCHEMA = "unsplit.preflight.v1"


def count(value, label, minimum=0):
    require(type(value) is int and minimum <= value < 2**63, "invalid " + label)
    return value


def geometry(record):
    require(isinstance(record, dict) and record.get("schema") == SCHEMA, "wrong report version")
    size = count(record.get("bytes"), "disk size", 1)
    parts = record.get("partitions")
    require(isinstance(parts, list) and 1 <= len(parts) <= 128, "unsupported partition count")
    last = 0
    result = []
    for part in parts:
        require(isinstance(part, dict), "invalid partition entry")
        start = count(part.get("start"), "offset", 1)
        length = count(part.get("size"), "length", 1)
        kind = part.get("type")
        require(isinstance(kind, str) and re.fullmatch(
            r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", kind), "invalid GPT type")
        require(start >= last and start + length <= size and not (start % 512 or length % 512),
                "overlapping, unordered or out-of-range partitions")
        last = start + length
        result.append((start, length, kind))
    return size, result


def usage(path):
    info = os.statvfs(path)
    return ((info.f_blocks - info.f_bfree) * info.f_frsize,
            info.f_bavail * info.f_frsize, info.f_files - info.f_ffree)


def boot_payload_bytes(directory, release):
    """Measure the current kernel and initramfs without reading their contents."""
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", release):
        return None
    total = 0
    for prefix in ("vmlinuz-", "initrd.img-"):
        try:
            entry = (directory / (prefix + release)).lstat()
        except OSError:
            return None
        if not stat.S_ISREG(entry.st_mode) or entry.st_size <= 0:
            return None
        total += entry.st_size
    return total


def disk_digest(pair_hash, disk, parts):
    require(re.fullmatch("[a-f0-9]{64}", pair_hash), "invalid USB pairing")
    ids = [UUID(value) for value in [disk["ptuuid"]] + [p["partuuid"] for p in parts]
           if isinstance(value, str)]
    require(len(set(ids)) == len(parts) + 1, "missing or duplicate GPT identifiers")
    require(all(i.int for i in ids), "empty GPT identifier")
    data = ":".join([pair_hash, *map(str, ids)])
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def linux_report(pair_hash=None):
    fields = "TYPE,MAJ:MIN,SIZE,START,PARTTYPE,FSTYPE,PTTYPE"
    if pair_hash is not None:
        fields += ",PTUUID,PARTUUID"
    data = json.loads(subprocess.check_output(
        ["lsblk", "--tree", "--json", "--bytes", "--output", fields], text=True))
    def dev(path):
        device = os.stat(path).st_dev
        return f"{os.major(device)}:{os.minor(device)}"
    require(os.path.ismount("/boot/efi"), "EFI partition must already be mounted")
    root = dev("/")
    require(all(dev(path) == root for path in ("/home", "/boot", "/usr", "/var")),
            "separate data or boot filesystems need a different migration profile")
    matches = [d for d in data["blockdevices"] if d["type"] == "disk" and d["pttype"] == "gpt"
               and any(p["maj:min"] == root for p in d.get("children", []))]
    require(len(matches) == 1, "a single directly mounted GPT root is required")
    disk, = matches
    parts = sorted(disk["children"], key=lambda p: int(p["start"]))
    require(all(p["type"] == "part" and p["parttype"] for p in parts), "unknown layout")
    def position(device, fs):
        found = [n for n, p in enumerate(parts) if p["maj:min"] == device and p["fstype"] == fs]
        require(len(found) == 1, "unsupported or ambiguous filesystem")
        return found[0]
    used, _, inodes = usage("/")
    mint = Path("/etc/linuxmint/info")
    info = mint.read_text() if mint.is_file() else ""
    profile = "mint-22.3-cinnamon" if ('EDITION="Cinnamon"' in info.splitlines() and
                                      'RELEASE=22.3' in info.splitlines()) else "unknown"
    host = inventory()
    report = dict(schema=SCHEMA, origin="linux", profile=profile, hardware=host,
                  boot_payload_bytes=boot_payload_bytes(Path("/boot"), os.uname().release),
                  bytes=disk["size"], used=used, inodes=inodes, root=position(root, "ext4"),
                  esp=position(dev("/boot/efi"), "vfat"), efi_free=usage("/boot/efi")[1],
                  partitions=[dict(type=p["parttype"].lower(), start=int(p["start"]) * 512,
                                   size=p["size"]) for p in parts])
    geometry(report)
    if pair_hash is not None:
        report["disk_sha256"] = disk_digest(pair_hash, disk, parts)
    return report


def load(path):
    file = Path(path)
    st = file.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_size <= 65536, "small regular JSON report required")
    # Reports may arrive on removable storage. Validate the opened object too,
    # and cap the actual read if the file changes between inspection and use.
    fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(fd)
        require(stat.S_ISREG(opened.st_mode) and os.path.samestat(st, opened), "report changed")
        raw = stream.read(65537)
        require(len(raw) <= 65536, "report too large")
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "duplicate JSON key")
        return result
    def invalid(_):
        raise ValueError("invalid JSON number")
    try:
        result = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique, parse_constant=invalid)
    except RecursionError as exc:
        raise ValueError("report nesting too deep") from exc
    pending = [(result, 0)]
    while pending:
        item, depth = pending.pop()
        require(depth <= 32, "report nesting too deep")
        if isinstance(item, (dict, list)):
            children = item.values() if isinstance(item, dict) else item
            pending.extend((child, depth + 1) for child in children)
    return result


def staging(used, inodes):
    return used + max(2 * GIB, (used + 9) // 10, inodes * 4096) + 8 * GIB


def plan(linux, windows=None):
    size, parts = geometry(linux)
    require(linux.get("origin") == "linux", "Linux report required")
    src, esp = count(linux.get("root"), "root index"), count(linux.get("esp"), "ESP index")
    require(max(src, esp) < len(parts) and parts[src][2] == LINUX and parts[esp][2] == ESP,
            "root or EFI type mismatch")
    used, inodes = count(linux.get("used"), "used bytes", 1), count(linux.get("inodes"), "inodes", 1)
    efree = count(linux.get("efi_free"), "EFI free bytes")
    require(used <= parts[src][1] and efree <= parts[esp][1], "invalid disk usage")
    # Estimate only. Installation must measure physical allocation and UKI sizes afresh.
    estimated = staging(used, inodes)
    # Estimate current, fallback and staged images using the installed pair as
    # a proxy. A future installer must measure the actual built artifacts.
    payload = linux.get("boot_payload_bytes")
    if payload is not None:
        count(payload, "kernel and initramfs size", 1)
    esp_budget = None if payload is None else 3 * max(32 * MIB, payload) + 66 * MIB
    issues = []
    result = dict(schema="unsplit.plan.v1", mode="read-only", live_writes=False,
                  release_gate="preview_only", firmware_changes=False,
                  reclaim_authorized=False, preserve_linux_until_acceptance=True,
                  staging_estimate_bytes=estimated, efi_estimate_bytes=esp_budget,
                  efi_free_bytes=efree, boot_payload_bytes=payload,
                  single_payload_shortfall_bytes=None if payload is None else max(0, payload - efree),
                  efi_shortfall_bytes=None if esp_budget is None else max(0, esp_budget - efree),
                  windows_shortfall_bytes=None,
                  additional_gib_to_free_on_windows=None,
                  original_root_bytes=parts[src][1], reclaim="blocked", blockers=issues)
    if linux.get("profile") != "mint-22.3-cinnamon":
        issues.append("unsupported_linux_profile")
    if esp_budget is None:
        issues.append("boot_payload_size_unknown")
    elif efree < esp_budget:
        issues.append("insufficient_efi_space")
    if windows is None:
        issues.append("windows_report_required")
        return result
    require(geometry(windows) == (size, parts) and windows.get("origin") == "windows",
            "Windows and Linux partition geometry differs")
    os_index = count(windows.get("os"), "Windows index")
    require(os_index < len(parts) and parts[os_index][2] == DATA, "Windows type mismatch")
    free = count(windows.get("free"), "Windows free bytes")
    require(free <= parts[os_index][1], "invalid Windows free bytes")
    result["windows_shortfall_bytes"] = max(0, estimated - free)
    result["additional_gib_to_free_on_windows"] = (result["windows_shortfall_bytes"] + GIB - 1) // GIB
    if free < estimated:
        issues.append("insufficient_windows_space")
    if windows.get("filesystem") != "NTFS" or windows.get("healthy") is not True:
        issues.append("ntfs_health_unconfirmed")
    if windows.get("hibernation_disabled") is not True:
        issues.append("full_shutdown_required")
    if windows.get("encryption") == "protected":
        details = linux.get("hardware")
        if not (isinstance(details, dict) and details.get("secure_boot") == "on" and
                details.get("setup_mode") == "off" and details.get("tpm_major") == "2"
                and windows.get("secure_boot") is True):
            issues.append("secure_boot_and_tpm_required")
        issues.append("physical_unlock_not_qualified")
    elif windows.get("encryption") != "decrypted":
        issues.append("encryption_unknown_or_transitioning")
    gap = [kind for _, _, kind in parts[os_index+1:src]]
    consecutive = all(parts[i][0] + parts[i][1] == parts[i+1][0] for i in range(os_index, src))
    if consecutive and src == os_index + 1:
        result["reclaim"] = "direct_extension_candidate"
    elif consecutive and src == os_index + 2 and gap == [RECOVERY]:
        result["reclaim"] = "requires_verified_winre_relocation"
        result["recovery_partition_offset_to_identify"] = parts[src-1][0]
        location = windows.get("winre_location_offset")
        result["winre_location"] = ("unknown" if location is None else
                                    "matches_unverified" if count(location, "WinRE offset", 1)
                                    == parts[src-1][0] else "reported_elsewhere")
        if result["winre_location"] == "reported_elsewhere":
            result["reclaim"] = "blocked"
    else:
        issues.append("nonadjacent_or_unsupported_reclaim")
    result["preserve_partition_offsets"] = [start for i, (start, _, _) in enumerate(parts)
                                             if i not in (os_index, src)]
    return result
