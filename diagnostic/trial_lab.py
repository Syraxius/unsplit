"""Exercise USB trial 08 under OVMF/KVM. Only synthetic files reach QEMU."""
from dataclasses import dataclass
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time
from uuid import UUID, uuid4

from trial import RELEASE, build, digest

KIT = Path("kit").resolve()
JUNCTION = Path(__file__).resolve().with_name("ntfs-junction-fixture.c")
SYSTEM = Path("systemd-test").resolve()
OVMF = Path("/usr/share/OVMF")
MIB = 1024 * 1024


@dataclass(frozen=True)
class Clock:
    """Independent emulated RTC and expected Mint interpretation, in minutes east."""
    zone: str = "Etc/UTC"
    hardware: int = 0
    local: int | None = None  # None selects UTC even in a non-UTC display zone.
    instant: int | None = None

    def now(self):
        return int(time.time()) if self.instant is None else self.instant

    def rtc(self, start):
        return "base=" + time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(start + self.hardware * 60))

    def install(self, root):
        adjtime = root / "etc/adjtime"
        adjtime.unlink(missing_ok=True)
        mode = "UTC" if self.local is None else "LOCAL"
        adjtime.write_text("0.0 0 0.0\n0\n" + mode + "\n")
        link = root / "etc/localtime"
        link.unlink(missing_ok=True)
        link.symlink_to("/usr/share/zoneinfo/" + self.zone)
        for zone in {self.zone, "Asia/Jakarta"}:
            path = Path("usr/share/zoneinfo") / zone
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).unlink(missing_ok=True)
            shutil.copyfile(Path("/") / path, root / path)

    def check(self, log, start, elapsed):
        match = re.search(r"OBSERVED UTC ([0-9]+)", log)
        expected = start + (self.hardware - (self.local or 0)) * 60
        if not match or not expected - 5 <= int(match[1]) <= expected + elapsed + 5:
            raise RuntimeError(f"expected {expected} at user-space handoff: " + log[-700:])


def run(*cmd, data=None):
    return subprocess.run(cmd, check=True, input=data, text=True, stdout=subprocess.PIPE).stdout.strip()


def sized(name, mib):
    with open(name, "xb") as image:
        image.truncate(mib * MIB)


def baseline(volume):
    # This boot record is synthetic. It is never used for a physical build.
    service_names = ("dbus systemd-logind NetworkManager display-manager bluetooth thermald "
                     "power-profiles-daemon ssh docker").split()
    return dict(schema="unsplit.boot.v1", volume=hashlib.sha256(UUID(volume).bytes).hexdigest(),
                boot=hashlib.sha256(uuid4().bytes).hexdigest(), role="original",
                release=RELEASE, image=digest(KIT / "kernel"),
                pci=dict(count=1, digest="1"*64), usb=dict(count=1, digest="2"*64),
                services=dict.fromkeys(service_names, "active"), failed=[], synced=True,
                clock_jump=False, storage=0, containers=0, handoff=True, protections=True, readonly=[])


def fixture(internal_check=None, clock=Clock(), *, disk_only=False):
    sized("disk", 768)
    esp = "size=143360, type=U\n" if internal_check else "size=2048\n"
    table = "label: gpt\n" + esp + "".join(f"size={n * 2048}\n" for n in (1, 512, 1, 128, 1, 1))
    if disk_only:
        table = "label: gpt\n" + esp + "".join(f"size={n * 2048}, type={t}\n" for n, t in (
            (1, "E3C9E316-0B5C-4DB8-817D-F92DF00215AE"), (512, "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"),
            (16, "DE94BBA4-06D1-4D40-A16A-BFD50179D6AC"), (128, "L"), (1, "L"), (1, "L")))
    run("sfdisk", "disk", data=table)
    parts = json.loads(run("sfdisk", "-J", "disk"))["partitiontable"]
    sized("windows", 512)
    run("mkntfs", "-FQ", "windows")
    if os.environ.get("UNSPLIT_TEST_JUNCTION") == "1":
        run("cc", "-Wall", "-Wextra", "-Werror", JUNCTION, "-lntfs-3g", "-o", "make-junction")
        Path("windows").rename("synthetic.ntfs")
        run("./make-junction")
        Path("synthetic.ntfs").rename("windows")
        print("Testing a synthetic Windows compatibility junction", flush=True)
    sized("mint", 128)
    for folder in ("home/demo", "etc", "sbin", "bin", "dev", "run", "proc", "sys"):
        Path("tree", folder).mkdir(parents=True, exist_ok=True)
    shutil.copy(KIT / "root/bin/busybox", "tree/bin/busybox")
    Path("tree/bin/sh").symlink_to("busybox")
    Path("tree/etc/mtab").symlink_to("/proc/self/mounts")
    Path("tree/etc/passwd").write_text("root:x:0:0:root:/:/bin/sh\n"
                                       "messagebus:x:101:101::/nonexistent:/bin/false\n"
                                       "demo:x:1000:1000:Demo:/home/demo:/bin/sh\n")
    Path("tree/etc/group").write_text("root:x:0:\nmessagebus:x:101:\ndemo:x:1000:\n")
    Path("tree/etc/fstab").write_text("/dev/nvme0n1p5 / ext4 defaults 0 1\n"
                                      "/dev/nvme0n1p1 /boot/efi vfat defaults 0 2\n")
    Path("tree/usr/lib/modules", RELEASE).mkdir(parents=True)
    Path("tree/usr/lib/os-release").write_text('ID=linuxmint\nVERSION_ID="22.3"\n')
    Path("tree/boot").mkdir()
    shutil.copy(KIT / "kernel", Path("tree/boot", "vmlinuz-" + RELEASE))
    sample = Path("tree/home/demo/data")
    sample.write_bytes(secrets.token_bytes(4 * MIB))
    os.link(sample, sample.with_name("hardlink"))
    os.setxattr(sample, "user.demo", b"copied")
    init = Path("tree/sbin/init")
    init.write_text(r"""#!/bin/busybox sh
set -eu
b=/bin/busybox
echo "OBSERVED UTC $($b date +%s)" >/dev/console
[ "$$" = 1 ]
$b stat -c '%a:%u:%g %n' / /run /run/unsplit /run/unsplit/lower
$b su -s /bin/sh demo -c 'test "$(/bin/busybox id -u)" = 1000 &&
    /bin/busybox grep -q " / overlay rw" /etc/mtab &&
    test -r /etc/fstab && test -r /home/demo/data &&
    test ! -x /run/unsplit' || {
    echo 'FAIL 08 - unprivileged login' >/dev/console
    $b poweroff -f
}
if [ -x /usr/bin/dbus-send ]; then
    $b su -s /bin/sh demo -c '/usr/bin/dbus-send --system --print-reply --reply-timeout=5000 \
        --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames' |
        $b grep -q org.freedesktop.DBus || {
        echo 'FAIL 08 - system bus as normal user' >/dev/console
        $b poweroff -f
    }
    echo 'PASS 08 - system bus as normal user' >/dev/console
fi
$b grep -q ' / overlay rw' /proc/mounts
$b grep -q ' /run/unsplit/host ntfs3 ro' /proc/mounts
$b grep -q ' /run/unsplit/lower ext4 ro' /proc/mounts
[ "$($b cat /sys/class/block/nvme0n1/ro)" = 1 ]
[ -s /run/unsplit-trial ]
[ ! -e /etc/ephemeral ]
echo temporary >/etc/ephemeral
[ ! -e /run/unsplit/lower/etc/ephemeral ]
$b grep -q nvme0n1p5 /run/unsplit/lower/etc/fstab
$b grep -q Unsplit /etc/fstab
[ /home/demo/data -ef /home/demo/hardlink ]
echo 'DIGEST  /home/demo/data' | $b sha256sum -c -
echo 'PASS 08 - copied root running' >/dev/console
$b poweroff -f
""".replace("DIGEST", digest(sample)))
    init.chmod(0o755)
    if SYSTEM.is_dir():
        print("Testing the systemd handoff", flush=True)
        shutil.copytree(SYSTEM, "tree", dirs_exist_ok=True, symlinks=True)
        test = init.rename("tree/check")
        test.write_text(test.read_text().replace('[ "$$" = 1 ]',
                                                 '[ "$($b cat /proc/1/comm)" = systemd ]'))
        if internal_check:
            test.write_text(test.read_text().replace("b=/bin/busybox", "b=/bin/busybox\n" + internal_check))
            os.chown("tree/home/demo", 1000, 1000)
        init.symlink_to("../usr/lib/systemd/systemd")
        Path("tree/etc/os-release").symlink_to("../usr/lib/os-release")
        units = Path("tree/etc/systemd/system")
        units.mkdir(parents=True, exist_ok=True)
        bus = ""
        if Path("tree/usr/bin/dbus-send").exists():
            print("Testing D-Bus as UID 1000", flush=True)
            bus = "Requires=dbus.service\nAfter=dbus.service\n"
        if internal_check and Path("tree/usr/bin/python3").exists():
            bus += "Requires=timers.target\nAfter=timers.target\n"
        (units / "default.target").write_text(
            "[Unit]\nDefaultDependencies=no\nRequires=trial.service\nAfter=trial.service\n")
        (units / "trial.service").write_text(
            f"[Unit]\nDefaultDependencies=no\n{bus}[Service]\nType=oneshot\nExecStart=/check\n"
            "StandardOutput=tty\nStandardError=tty\nTTYPath=/dev/console\n")
    clock.install(Path("tree"))
    for file in ("tree/var/lib/dpkg/status", "tree/usr/lib/systemd/systemd"):
        path = Path(file)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("synthetic lab\n")
    run("mke2fs", "-q", "-t", "ext4", "-F", "-d", "tree", "mint")
    Path("PAIR.ID").write_bytes(secrets.token_bytes(32))
    pair = digest(Path("PAIR.ID"))
    fields = [pair, str(Path("disk").stat().st_size // 512), parts["id"].lower()]
    for p in parts["partitions"]:
        fields.extend(str(p[key]).lower() for key in ("start", "size", "uuid", "type"))
    for name in ("windows", "mint"):
        fields.append(run("blkid", "-p", "-s", "UUID", "-o", "value", name).lower())
    layout = hashlib.sha256(("\n".join(fields) + "\n").encode()).hexdigest()
    target = dict(pair_sha256=pair, disk_sha256="b" * 64, layout=layout)
    target["before"] = baseline(fields[-1])
    Path("target.json").write_text(json.dumps(target))
    if disk_only:
        return parts, target
    token = build(KIT, Path("out").resolve(), target, lab=True)
    build(KIT, Path("reuse").resolve(), target, lab=True, existing_token=token)
    if Path("reuse/PREP08.cmd").exists():
        raise RuntimeError("read-only loader included a Windows launcher")
    sized("usb", 96)
    run("sfdisk", "usb", data="label: dos\nstart=2048,type=c\n")
    run("mkfs.vfat", "-F32", "--offset", "2048", "usb")
    run("mmd", "-i", "usb@@1M", "::/EFI", "::/EFI/BOOT", "::/UNSPLIT6")
    run("mcopy", "-i", "usb@@1M", "PAIR.ID", "::/UNSPLIT6/")
    run("mcopy", "-i", "usb@@1M", "out/BOOTX64.EFI", "::/EFI/BOOT/")
    with open("disk", "r+b") as dst, open("mint", "rb") as src:
        dst.seek(parts["partitions"][4]["start"] * 512)
        shutil.copyfileobj(src, dst)
    return token, parts["partitions"][2]["start"] * 512


def disk_hash(span=None):
    h = hashlib.sha256()
    with open("disk", "rb") as f:
        if span:
            h.update(f.read(span))
            f.seek(512 * MIB, 1)
        while chunk := f.read(MIB):
            h.update(chunk)
    return h.digest()


def boot(label, expected, writing=False, clock=Clock()):
    before = disk_hash(offset if writing else None)
    usb = digest(Path("usb"))
    shutil.copy(OVMF / "OVMF_VARS_4M.fd", "vars")
    start, tick = clock.now(), time.monotonic()
    cmd = ["qemu-system-x86_64", "-machine", "q35,accel=kvm", "-cpu", "host", "-rtc", clock.rtc(start),
           "-m", "2048", "-smp", "2", "-smbios", "type=1,product=UnsplitLab08",
           "-drive", f"if=pflash,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.fd",
           "-drive", "if=pflash,format=raw,file=vars",
           "-drive", "file=usb,if=none,id=usb,format=raw", "-device", "qemu-xhci",
           "-device", "usb-storage,drive=usb,removable=on,bootindex=1",
           "-drive", "file=disk,if=none,id=nv,format=raw",
           "-device", "nvme,serial=LAB,drive=nv", "-display", "none",
           "-serial", "stdio", "-no-reboot", "-nic", "none"]
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=55)
    except subprocess.TimeoutExpired as e:
        print((e.output or b"")[-1800:].decode(errors="replace"))
        raise
    log = result.stdout.decode(errors="replace")
    if "Correct links count" in log:
        raise RuntimeError("Unexpected NTFS3 link-count correction during USB trial")
    if "PASS 08" in expected and (SYSTEM / "usr/bin/dbus-send").exists():
        if "PASS 08 - system bus as normal user" not in log:
            raise RuntimeError("missing unprivileged D-Bus check\n" + log[-1800:])
    if (result.returncode or expected not in log or
            ("STOP 08" in log) != ("PASS 08" not in expected)):
        raise RuntimeError(label + "\n" + log[-1800:])
    if disk_hash(offset if writing else None) != before or digest(Path("usb")) != usb:
        raise RuntimeError("unexpected persistent changes")
    if "PASS 08" in expected:
        clock.check(log, start, time.monotonic() - tick)
    print("PASS", label, flush=True)


def reset_windows(name="windows"):
    with open("disk", "r+b") as dst, open(name, "rb") as src:
        dst.seek(offset)
        shutil.copyfileobj(src, dst)


def arm(token, age=0, clock=Clock()):
    Path("ARM08.TXT").write_text(f"{token} {clock.now() - age}")
    run("mcopy", "-o", "-i", "usb@@1M", "ARM08.TXT", "::/")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        # A non-UTC display zone must not change a UTC hardware clock.
        token, offset = fixture(clock=Clock("Asia/Kathmandu"))
        reset_windows()
        good = "PASS 08 - copied root running"
        arm(token)
        boot("copy, verify, switch_root and RAM writes", good, True)
        boot("read-only repeat boot", good)
        run("mcopy", "-o", "-i", "usb@@1M", "reuse/BOOTX64.EFI", "::/EFI/BOOT/")
        boot("replacement loader reuses the verified copy", good)
        reset_windows()
        boot("replacement refuses missing copy even when armed", "Existing copy required. No writes.")
        run("mcopy", "-o", "-i", "usb@@1M", "out/BOOTX64.EFI", "::/EFI/BOOT/")
        run("mdel", "-i", "usb@@1M", "::/ARM08.TXT")
        boot("unarmed", "Missing Windows preparation.")
        arm(token, 90000)
        boot("stale", "Expired approval")
        arm("a" * 64)
        boot("wrong token", "Wrong approval.")
        arm(token)
        shutil.copyfile("windows", "unsafe")
        run("ntfscp", "-f", "unsafe", "PAIR.ID", "/hiberfil.sys")
        reset_windows("unsafe")
        boot("hibernation", "Hibernation file present.")
        shutil.copyfile("windows", "unsafe")
        run("ntfscp", "-f", "unsafe", "PAIR.ID", "/HibERfIL.sYs")
        reset_windows("unsafe")
        boot("mixed-case hibernation", "Hibernation file present.")
        reset_windows()
        target = json.loads(Path("target.json").read_text())
        target["before"]["volume"] = "0" * 64
        stale = build(KIT, Path("stale").resolve(), target, lab=True)
        run("mcopy", "-o", "-i", "usb@@1M", "stale/BOOTX64.EFI", "::/EFI/BOOT/")
        arm(stale)
        boot("mismatched original observation", "Invalid original Mint baseline. No writes.")
        run("mcopy", "-o", "-i", "usb@@1M", "out/BOOTX64.EFI", "::/EFI/BOOT/")
        arm(token)
        # A copy can match rsync yet still lack required Mint evidence.
        # The failed gate must leave it incomplete even on the next boot.
        run("debugfs", "-w", "-R", "rm /var/lib/dpkg/status", "mint")
        source = json.loads(run("sfdisk", "-J", "disk"))["partitiontable"]["partitions"][4]
        with open("disk", "r+b") as disk, open("mint", "rb") as mint:
            disk.seek(source["start"] * 512)
            shutil.copyfileobj(mint, disk)
        boot("incomplete installation", "Offline equivalence check failed. No completion marker.", True)
        boot("incomplete copy cannot be reused or overwritten", "Partial trial found. No overwrite.")
        sized("padding", 136)
        run("ntfscp", "-f", "windows", "padding", "/padding")
        reset_windows()
        boot("reserve", "Free another")
        run("sfdisk", "--part-uuid", "disk", "4", "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
        boot("changed layout", "Disk or partition mismatch.")
