"""Run the shutdown hook as PID 1 on disposable NTFS and ext4 files, without host mounts."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from trial import KERNEL_SHA, digest

HERE = Path(__file__).resolve().parent
# Use the exact trial kernel, modules and BusyBox. Only the guest sees /oldroot.
INIT = r"""#!/bin/busybox sh
[ "$$" = 1 ] && [ -n "$case09" ] || exit 1
export PATH=/bin HOME=/ LC_ALL=C
/bin/busybox --install -s /bin
set -eu
trap 'echo "FAIL setting up case"; poweroff -f' EXIT
/bin/mount -n -t devtmpfs devtmpfs /dev
/bin/mount -n -t proc proc /proc
/bin/mount -n -t sysfs sysfs /sys
while read -r mod; do insmod "$mod"; done </load
for i in $(seq 1 60); do [ ! -b /dev/nvme0n1p3 ] || break; sleep .1; done
/bin/mount -n -t ntfs3 -o rw,sparse,noexec,nosuid,nodev,noatime /dev/nvme0n1p3 /outer
mkdir /outer/Unsplit-demo
cd /outer/Unsplit-demo
/bin/truncate -s 64M mint.ext4
loop=$(/bin/losetup -f --show mint.ext4)
echo "$loop" >/device
/bin/mke2fs -q -t ext4 -F "$loop"
hash=$(/bin/blkid -p -s UUID -o value "$loop" | sha256sum |cut -d' ' -f1)
printf 'lab=1\ntoken=demo\nimage_uuid_hash=%s\n' "$hash" >/profile
echo demo >active09
cd /
/bin/mount -n -t ext4 -o rw,noatime,nodiscard,errors=remount-ro "$loop" /oldroot
echo test >/oldroot/proof
case "$case09" in
marker) echo wrong >/outer/Unsplit-demo/active09 ;;
uuid) echo image_uuid_hash=incorrect >>/profile ;;
escaped) mkdir '/oldroot/one two'; /bin/mount -n -t tmpfs tmpfs '/oldroot/one two' ;;
child) mkdir /oldroot/test; /bin/mount -n -t tmpfs tmpfs /oldroot/test ;;
outer) mkdir /hidden; /bin/mount -n --move /outer /hidden ;;
busy) cd /oldroot; /bin/busybox sleep 30 & cd / ;;
transient) cd /oldroot; /bin/busybox sleep 2 & cd / ;;
sysbusy)
    mkdir /oldroot/sys
    /bin/mount -n -t sysfs sysfs /oldroot/sys
    cd /oldroot/sys
    /bin/busybox sleep 30 &
    cd /
    /bin/umount -n /oldroot/sys && exit 1
    ;;
fakesys) mkdir /oldroot/sys; /bin/mount -n -t tmpfs tmpfs /oldroot/sys ;;
autoclear) /bin/losetup -d "$loop" ;;
duplicate) /bin/losetup -r -f /outer/Unsplit-demo/mint.ext4 ;;
check) printf '#!/bin/busybox sh\nexit 4\n' > /bin/e2fsck; chmod 755 /bin/e2fsck ;;
after) mkdir /outer/held; /bin/mount -n -t tmpfs tmpfs /outer/held ;;
loop) echo /dev/not-a-loop >/device ;;
clean) ;;
*) echo 'BAD TEST'; exit 1 ;;
esac
sync
echo "CASE $case09"
trap - EXIT
exec /shutdown poweroff
"""
FAILURES = {
    "fakesys": "verify old sysfs (exit 1)",
    "duplicate": "check Mint loop mapping (exit 1)",
    "marker": "verify active session marker (exit 1)",
    "uuid": "verify image UUID (exit 1)",
    "loop": "identify the Mint loop device (exit 1)",
    "escaped": "validate child mount path (exit 1)",
    "outer": "verify writable Windows mount (exit 1)",
    "busy": "unmount Mint root (exit 32)",
    "check": "check ext4 (exit 4)",
    "after": "unmount Windows storage (exit 32)",
}


def test_shutdown(kernel, ramfs):
    if digest(kernel) != KERNEL_SHA:
        raise ValueError("unexpected trial kernel")
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / "root"
        root.mkdir()
        for name in ("bin", "lib", "lib64", "modules"):
            shutil.copytree(ramfs / name, root / name, symlinks=True)
        for name in ("dev", "proc", "sys", "tmp", "run", "etc", "outer", "oldroot"):
            (root / name).mkdir()
        shutil.copyfile(ramfs / "load", root / "load")
        shutil.copyfile(HERE / "internal-shutdown", root / "shutdown")
        (root / "init").write_text(INIT)
        for name in ("init", "shutdown"):
            (root / name).chmod(0o755)
        subprocess.run(["bash", "-eo", "pipefail", "-c",
                        "find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 > ../initrd"],
                       cwd=root, check=True)

        def run(*cmd, data=None):
            try:
                output = subprocess.run(cmd, input=data, cwd=work, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, check=True, timeout=15 if cmd[0]=='qemu-system-x86_64' else 30).stdout
            except subprocess.TimeoutExpired as error:
                # Only the disposable guest may be terminated in a deliberate
                # busy-storage hold. The production hook never powers off here.
                if (cmd[0]!='qemu-system-x86_64' or name not in FAILURES or
                        b'Power-off blocked' not in (error.stdout or b'')):
                    raise
                output=error.stdout
            else:
                if cmd[0]=='qemu-system-x86_64' and name in ('busy','after'):
                    raise RuntimeError(f'{name}: guest exited despite busy storage')
            return output.decode(errors="replace")

        run("truncate", "-s", "128M", "volume")
        run("mkntfs", "-F", "-Q", "volume")
        run("truncate", "-s", "136M", "seed")
        run("sfdisk", "-q", "seed", data=b"label: gpt\nsize=2048\nsize=2048\nsize=262144\n")
        run("dd", "if=volume", "of=seed", "bs=1M", "seek=3", "conv=notrunc")
        for name in ("clean", "child", "sysbusy", "transient", "autoclear", *FAILURES):
            run("cp", "--reflink=auto", "seed", "disk")
            log = run("qemu-system-x86_64", "-nodefaults", "-machine", "q35,accel=kvm",
                      "-cpu", "host", "-m", "768", "-smp", "2", "-kernel", kernel,
                      "-initrd", "initrd", "-append", "rdinit=/init quiet console=ttyS0 "
                      f"loglevel=3 panic=-1 case09={name}", "-serial", "stdio", "-display", "none",
                      "-no-reboot", "-drive", "file=disk,if=none,id=nv,format=raw",
                      "-device", "nvme,serial=LAB,drive=nv")
            expected = ("STOP 09 shutdown. Step: " + FAILURES[name] if name in FAILURES
                        else "PASS 09 - clean ext4, loop detached, NTFS closed")
            if (expected not in log or ("PASS 09" in log) == (name in FAILURES)
                    or ("STOP 09" in log) != (name in FAILURES)):
                raise RuntimeError(log[:600] + log[-600:])
            run("dd", "if=disk", "of=closed", "bs=1M", "skip=3", "count=128")
            files = run("ntfsls", "-f", "-p", "/Unsplit-demo", "closed").splitlines()
            if any(f.startswith("stop09-") for f in files) != (name in FAILURES and name not in ("loop","outer","marker")):
                raise RuntimeError(f"{name}: unexpected diagnostic {files}")
            # Unmounting Windows follows removal of the marker.
            if "mint.ext4" not in files or ("active09" in files) != (name in FAILURES and name != "after"):
                raise RuntimeError(f"{name}: unexpected files {files}")
            print("PASS", name, flush=True)


if __name__ == "__main__":
    test_shutdown(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True))
