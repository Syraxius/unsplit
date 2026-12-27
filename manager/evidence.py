"""Local Linux readers for the Mint 09 migration verifier. No mounts or repairs."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import UUID

from manager.equivalence import BOOT, DIGESTS, SERVICES, TREE, boot_evidence, tree_evidence
from manager.plan import require


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(row):
    # ASCII JSON escapes arbitrary Linux filenames decoded with surrogateescape.
    return json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"


def command(name, *args):
    return subprocess.check_output(["/usr/bin/" + name, *args], text=True,
                                   env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})


def mount(root, offline):
    args = ["--json", "--mountpoint", str(root), "--output", "SOURCE,FSROOT,FSTYPE,UUID,OPTIONS"]
    if offline:
        args.append("--submounts")
    rows = json.loads(command("findmnt", *args))["filesystems"]
    require(len(rows) == 1, "expected one root mount")
    row = rows[0]
    require(row["fstype"] == "ext4" and row["fsroot"] == "/", "whole ext4 root required")
    if offline:
        require("ro" in row["options"].split(",") and not row.get("children")
                and os.statvfs(root).f_flag & os.ST_RDONLY, "unmounted children and read-only root required")
        dev = root.stat().st_dev
        require(dev != os.stat("/").st_dev, "cannot scan the running root")
        number = f"{os.major(dev)}:{os.minor(dev)}"
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            parts = line.split()
            if parts[2] == number:
                require("ro" in parts[5].split(","), "writable alias of offline volume")
    uuid = row["uuid"]
    require(isinstance(uuid, str) and UUID(uuid).int, "filesystem UUID unavailable")
    return sha(UUID(uuid).bytes), row["source"]


def read_file(path):
    # Only regular files are opened. All parents in an offline tree are
    # checked directories on one immutable, trusted mount.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(fd).st_mode), "expected regular file")
        return hashlib.file_digest(stream, "sha256").hexdigest()


SUBSETS = {
    "kernel": ("boot/", "usr/lib/modules/", "usr/lib/firmware/", "lib/modules/", "lib/firmware/"),
    "packages": ("var/lib/dpkg/", "usr/lib/", "usr/bin/", "usr/sbin/", "opt/"),
    "configuration": ("etc/", "boot/", "usr/lib/systemd/"),
}


def entries_of(root):
    """Never stat the referent of a symlink, including absolute links inside the offline tree."""
    pending = [root]
    while pending:
        path = pending.pop()
        st = path.lstat()
        yield path, st
        if stat.S_ISDIR(st.st_mode):
            pending.extend(path / n for n in sorted(os.listdir(path), key=os.fsencode, reverse=True))


def scan(root, volume):
    """Hash a tree in bytewise path order with memory proportional to hard links and directory width."""
    hashes = {name: hashlib.sha256() for name in DIGESTS}
    links, kernels = {}, {}
    entries = size = 0
    device = root.stat().st_dev
    required = {"var/lib/dpkg/status", "usr/lib/systemd/systemd", "etc/fstab"}
    for path, st in entries_of(root):
        key = path.relative_to(root).as_posix()
        require(st.st_dev == device, "nested filesystem")
        kind = stat.S_IFMT(st.st_mode)
        attrs = sorted((os.fsencode(k).hex(), sha(os.getxattr(path, k, follow_symlinks=False)))
                       for k in os.listxattr(path, follow_symlinks=False))
        metadata = [key, st.st_mode, st.st_uid, st.st_gid, st.st_mtime_ns, attrs]
        value = None
        if stat.S_ISREG(st.st_mode):
            value = read_file(path)
            size += st.st_size
            required.discard(key)
            if re.fullmatch(r"boot/vmlinuz-[^/]+", key):
                kernels[key.removeprefix("boot/vmlinuz-")] = value
        elif stat.S_ISLNK(st.st_mode):
            value = os.readlink(path)
        elif stat.S_ISBLK(st.st_mode) or stat.S_ISCHR(st.st_mode):
            value = st.st_rdev
        elif not (stat.S_ISDIR(st.st_mode) or stat.S_ISFIFO(st.st_mode) or stat.S_ISSOCK(st.st_mode)):
            raise ValueError("unsupported inode")
        link = None
        if st.st_nlink > 1 and not stat.S_ISDIR(st.st_mode):
            group = links.setdefault(st.st_ino, [key, st.st_nlink])
            group[1] -= 1
            link = group[0]
        content = [key, kind, value]
        topology = [key, link, value if stat.S_ISLNK(st.st_mode) else None]
        hashes["contents"].update(encode(content))
        hashes["metadata"].update(encode(metadata))
        hashes["links"].update(encode(topology))
        for section, prefixes in SUBSETS.items():
            if key.startswith(prefixes):
                hashes[section].update(encode([content, metadata, topology]))
        entries += 1
    require(all(remaining == 0 for _, remaining in links.values()), "incomplete hard-link group")
    require(not required and kernels, "incomplete Mint installation")
    result = dict(schema=TREE, volume=volume, entries=entries, bytes=size, kernels=kernels,
                  hashes={key: h.hexdigest() for key, h in hashes.items()})
    tree_evidence(result)
    return result


def tree_snapshot(path):
    require(os.geteuid() == 0, "read the complete offline root as root")
    root = Path(path).resolve(strict=True)
    identity = mount(root, True)
    result = scan(root, identity[0])
    require(identity == mount(root, True), "root mount changed while reading")
    return result


def inventory(bus, sys=Path("/sys")):
    rows = []
    for node in sorted((sys / "bus" / bus / "devices").iterdir()):
        if bus == "pci":
            values = [node.name, *[(node / field).read_text().strip() for field in
                                    ("vendor", "device", "subsystem_vendor", "subsystem_device", "class")]]
        else:
            if ":" not in node.name:
                continue  # USB device, not an interface
            parent = node.resolve(strict=True).parent
            values = [(parent / field).read_text().strip()
                      for field in ("idVendor", "idProduct")]
            values.extend((node / field).read_text().strip() for field in
                          ("bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol"))
        driver = node / "driver"
        rows.append([*values, driver.resolve(strict=True).name if driver.is_symlink() else "unbound"])
    return {"count": len(rows), "digest": sha(encode(sorted(rows)))}


MASKS = {
    "systemd-hibernate.service", "udisks2.service", "sleep.target", "hibernate.target",
    "suspend.target", "hybrid-sleep.target", "suspend-then-hibernate.target", "fstrim.timer",
    "casper-md5check.service", "apt-daily-upgrade.timer", "apt-daily-upgrade.service", "fwupd.service",
}
TRIAL_ARGS = ("ro noresume rdinit=/init efi=noruntime systemd.gpt_auto=no fstab=no "
              "systemd.swap=no quiet loglevel=3 panic=0 unsplit.trial=09 console=tty0").split()


def check_args(args, trial):
    if trial:
        return sorted(args) == sorted(TRIAL_ARGS + ["systemd.mask=" + s for s in MASKS])
    # Refuse to silently drop custom parameters when switching to the trial UKI.
    root = [x for x in args if x.startswith("root=")]
    return len(root) == 1 and "ro" in args and all(
        x in ("ro", "quiet", "splash", "vt.handoff=7", "---") or x.startswith(("root=", "BOOT_IMAGE="))
        for x in args)


def services():
    states = {}
    for name in SERVICES:
        values = command("systemctl", "show", name + ".service", "-p", "LoadState", "-p", "ActiveState")
        row = dict(line.split("=", 1) for line in values.splitlines())
        states[name] = "absent" if row["LoadState"] == "not-found" else row["ActiveState"]
    failed = command("systemctl", "list-units", "--failed", "--plain", "--no-legend", "--no-pager", "--full")
    return states, sorted(line.split()[0] for line in failed.splitlines() if line.strip())


def trial_handoff(device):
    if not re.fullmatch(r"/dev/loop[0-9]+", device):
        return False
    host = Path("/run/initramfs/outer")
    outer = command("findmnt", "--noheadings", "--output", "FSTYPE", "--mountpoint", str(host))
    backing = Path("/sys/class/block") / Path(device).name / "loop/backing_file"
    path = Path(backing.read_text().rstrip("\n"))
    return (outer.strip() == "ntfs3" and path.parent.parent == host
            and path.parent.name.startswith("Unsplit-") and path.name == "mint.ext4"
            and path.is_file() and path.stat().st_dev == host.stat().st_dev
            and Path("/run/unsplit-trial").read_text().startswith("Unsplit 09 "))


def trial_masks():
    raw = command("systemctl", "list-unit-files", "--state=masked-runtime", "--no-legend",
                  "--no-pager", "--full")
    return {line.split()[0] for line in raw.splitlines() if line.strip()}


def readonly_partitions():
    rows = json.loads(command("lsblk", "--list", "--json", "--output",
                              "TYPE,FSTYPE,RO,UUID"))["blockdevices"]
    return sorted(sha(UUID(row["uuid"]).bytes) for row in rows
                  if row["type"] == "part" and row["fstype"] == "ext4"
                  and row["ro"] is True and row["uuid"])


def events(lines):
    # Compare the realtime and monotonic clocks in one boot. A large early
    # jump still matters if the wall clock is synchronized by collection time.
    start = None
    jump = False
    storage = containers = 0
    for line in lines:
        entry = json.loads(line)
        elapsed = int(entry["__MONOTONIC_TIMESTAMP"])
        offset = int(entry["__REALTIME_TIMESTAMP"]) - elapsed
        if start is None:
            # journald replays the kernel ring buffer after the root handoff.
            # A long initramfs can delay receipt of a genuine boot message.
            # Only use the kernel source time to establish early coverage.
            # Both clocks for the offset must still be measured at receipt.
            early = elapsed <= 10_000_000
            if not early and entry.get("_TRANSPORT") == "kernel":
                source = entry.get("_SOURCE_MONOTONIC_TIMESTAMP")
                early = (isinstance(source, str) and source.isascii() and source.isdecimal()
                         and 0 <= int(source) <= 10_000_000 and elapsed < 120_000_000)
            require(early, "early journal unavailable")
            start = offset
        if elapsed <= 120_000_000 and abs(offset - start) > 5_000_000:
            jump = True
        message = entry.get("MESSAGE")
        if not isinstance(message, str):
            continue
        if entry.get("_TRANSPORT") == "kernel" and re.search(
                r"ntfs3.*(?:correct links count|error|fail|corrupt)|EXT4-fs (?:warning|error)|"
                r"\bI/O error\b|Buffer I/O|blk_update_request:|nvme.*timeout", message, re.I):
            storage += 1
        if entry.get("_SYSTEMD_UNIT") == "docker.service" and "failed to start container" in message:
            containers += 1
    require(start is not None, "no boot journal")
    return jump, storage, containers


def boot_id():
    return sha(UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip()).bytes)


def boot_snapshot():
    require(os.geteuid() == 0, "read the full system journal as root")
    volume, device = mount(Path("/"), False)
    args = Path("/proc/cmdline").read_text().split()
    trial = "unsplit.trial=09" in args
    if trial:
        handoff = trial_handoff(device)
    else:
        handoff = device.startswith("/dev/") and not device.startswith("/dev/loop")
    release = os.uname().release
    image = read_file(Path("/boot") / ("vmlinuz-" + release))
    states, failed = services()
    synced = command("timedatectl", "show", "-p", "NTPSynchronized", "--value").strip()
    require(synced in ("yes", "no"), "time service unavailable")
    with subprocess.Popen(["/usr/bin/journalctl", "--boot=0", "--no-pager", "--quiet", "--output=json",
                           "--output-fields=MESSAGE,_TRANSPORT,_SYSTEMD_UNIT,_SOURCE_MONOTONIC_TIMESTAMP"],
                          stdout=subprocess.PIPE, text=True, env={"LC_ALL": "C"}) as process:
        jump, storage, containers = events(process.stdout)
        require(process.wait() == 0, "boot journal unavailable")
    result = dict(schema=BOOT, role="trial" if trial else "original",
                  boot=boot_id(),
                  volume=volume, release=release, image=image, pci=inventory("pci"), usb=inventory("usb"),
                  services=states, failed=failed, synced=synced == "yes", clock_jump=jump,
                  storage=storage, containers=containers, handoff=handoff,
                  readonly=readonly_partitions() if trial else [],
                  protections=check_args(args, trial) and (not trial or trial_masks() == MASKS))
    boot_evidence(result)
    return result
