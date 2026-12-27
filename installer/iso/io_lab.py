"""Compare plain ext4 and ext4 over NTFS on disposable emulated NVMe."""
import argparse
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tempfile

from build_guest import tools
from vm import preflight, QEMU

INIT = r"""#!/bin/busybox sh
set -eu
export PATH=/bin
busybox --install -s /bin 2>/dev/null || :
trap 'echo BENCH-STOP; poweroff -f' EXIT
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
[ "$$" = 1 ] && [ "$(cat /sys/class/dmi/id/product_name)" = UnsplitIOFixture ] || exit 1
while read -r mod; do insmod "$mod"; done </load
sleep 2
for c in /sys/class/nvme/nvme*; do
    case "$(tr -d ' ' <"$c/serial")" in
        IO-BASE) base=/dev/$(basename "$c")n1 ;;
        IO-OUTER) outer=/dev/$(basename "$c")n1 ;;
        *) exit 1 ;;
    esac
done
mkdir /plain /nested /outer
/bin/mkntfs -FQ "$outer"
/bin/mount -t ntfs3 -o rw,sparse,noexec,nosuid,nodev,noatime "$outer" /outer
dd if=/dev/zero of=/outer/system.raw bs=1M count=2048 conv=fsync
loop=$(/bin/losetup -f --show /outer/system.raw)
for dev in "$base" "$loop"; do
    [ "$(blockdev --getsize64 "$dev")" = 2147483648 ]
    /bin/mkfs.ext4 -q -F -E nodiscard,lazy_itable_init=0,lazy_journal_init=0 "$dev"
done
/bin/mount -t ext4 -o noatime "$base" /plain
/bin/mount -t ext4 -o noatime "$loop" /nested
mount -t tmpfs -o size=1G tmpfs /tmp
dd if=/dev/urandom of=/tmp/data bs=1M count=512
expected=$(sha256sum /tmp/data | cut -d' ' -f1)
time_now() { cut -d' ' -f1 /proc/uptime; }
measure() {
    path=/$1/data
    sync
    echo 3 >/proc/sys/vm/drop_caches
    start=$(time_now)
    dd if=/tmp/data of="$path" bs=1M count=512 conv=fsync
    sync
    done_write=$(time_now)
    echo 3 >/proc/sys/vm/drop_caches
    start_read=$(time_now)
    dd if="$path" of=/dev/null bs=1M count=512
    done_read=$(time_now)
    [ "$(sha256sum "$path" | cut -d' ' -f1)" = "$expected" ]
    echo "SAMPLE $1 $start $done_write $start_read $done_read"
}
for name in plain nested nested plain plain nested nested plain; do measure "$name"; done
umount /nested
umount /plain
losetup -d "$loop"
umount /outer
echo BENCH-OK
trap - EXIT
poweroff -f
"""


def run(source, work):
    root = work/'root'
    (root/'bin').mkdir(parents=True)
    tools(root, ['mkntfs', 'mkfs.ext4'])
    (root/'init').write_text(INIT)
    (root/'init').chmod(0o755)
    with (work/'bench.gz').open('xb') as out:
        out.write((source/'ramdisk').read_bytes())
        subprocess.run(['bash', '-eo', 'pipefail', '-c',
                        'find . -print0 | cpio --quiet --null --owner=0:0 -o -H newc | gzip -1'],
                       cwd=root, stdout=out, check=True)
    args = [QEMU, '-no-user-config', '-nodefaults', '-no-reboot', '-machine', 'q35,accel=kvm',
            '-cpu', 'host', '-smp', '4', '-m', '4096', '-nic', 'none', '-monitor', 'none',
            '-display', 'none', '-serial', 'stdio', '-smbios', 'type=1,product=UnsplitIOFixture',
            '-sandbox', 'on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny',
            '-kernel', source/'kernel', '-initrd', 'bench.gz', '-append', 'console=ttyS0 quiet panic=5 rdinit=/init']
    for disk, gib in [('BASE', 2), ('OUTER', 4)]:
        with (work/disk).open('xb') as f:
            f.truncate(gib*1024**3)
        args += ['-drive', f'file={disk},format=raw,cache=none,if=none,id={disk}',
                 '-device', f'nvme,serial=IO-{disk},drive={disk}']
    result = subprocess.run(args, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=300, check=True).stdout.decode(errors='replace')
    if 'BENCH-OK' not in result or 'BENCH-STOP' in result:
        raise RuntimeError(result[-1200:])
    for side in ('plain', 'nested'):
        samples = re.findall(r'^SAMPLE '+side+r' ([\d. ]+)\r?$',result,re.M)
        if len(samples)!=4:
            raise ValueError('Incomplete benchmark')
        pairs = [list(map(float, row.split())) for row in samples]
        for label, rates in [('write',[512/(b-a) for a,b,c,d in pairs]),
                             ('read',[512/(d-c) for a,b,c,d in pairs])]:
            print(side, label, 'MiB/s', *(round(v,1) for v in rates), 'median', round(statistics.median(rates),1))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path,help='Trusted local native_lab conversion output')
    args = cli.parse_args()
    preflight()
    with tempfile.TemporaryDirectory() as tmp:
        if shutil.disk_usage(tmp).free<8*1024**3:
            raise OSError('Allow 8 GiB for disposable disks')
        run(args.source.resolve(),Path(tmp))
