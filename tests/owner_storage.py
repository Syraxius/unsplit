"""Full owner-key cycle with a synthetic Linux root and disposable NTFS."""
import argparse
import hashlib
from functools import partial
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import time
import uuid

from test_boot_safety import registry

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'installer/iso'))
from build_guest import copy_modules, native_template
from native_lab import fixture
from owner_lab import exercise, prepare
from power_lab import digest
from secure_boot_lab import secure_machine

# PID 1 in the synthetic system checks the writable session and immediately
# invokes the same final shutdown stage as the installed system.
INIT = """#!/bin/busybox sh
set -eu
cd /run/initramfs
. ./profile
[ ! -e "outer/UnsplitOS-$token/restart.req" ]
[ -f "outer/UnsplitOS-$token/active09" ]
echo OWNER-ROOT-RUNNING
/bin/busybox pivot_root . oldroot
exec /shutdown poweroff
"""


def conversion(source, kernel, *, local_zone=None, sata=False):
    release = kernel.name.removeprefix('vmlinuz-')
    if kernel != Path('/boot')/('vmlinuz-'+release) or kernel.is_symlink():
        raise ValueError('Use a trusted installed Debian kernel under /boot')
    shutil.copyfile(kernel, source/'kernel')
    image = uuid.uuid4()
    initrd = source/'initrd'
    native_template(initrd)
    drivers = ('nvme', 'loop', 'ext4', 'ntfs3', 'nls_utf8', 'nls_iso8859-1')
    copy_modules(initrd, release, drivers + (('ahci','sd_mod','sr_mod') if sata else ()))
    kernel_hash = digest(kernel).hex()
    image_hash = hashlib.sha256((str(image)+'\n').encode()).hexdigest()
    (initrd/'profile').write_text(
        f'release={release}\nnew_uuid={image}\nkernel_hash={kernel_hash}\nimage_uuid_hash={image_hash}\n'
        f'token={image.hex}\ncap={16<<30}\nreserve={42<<30}\nlab=0\n')
    with (source/'ramdisk').open('xb') as out:
        sp.run(['bash', '-eo', 'pipefail', '-c',
                'find . -print0 | cpio --quiet --null --owner=0:0 -o -H newc | gzip -1'],
               cwd=initrd, check=True, stdout=out)
    root = source/'root'
    for folder in ('bin', 'sbin', 'dev', 'sys', 'proc', 'run', 'etc', 'boot/unsplit',
                   'usr/lib/systemd', 'usr/lib/modules/'+release):
        (root/folder).mkdir(parents=True)
    (root/'etc/fstab').touch()
    if local_zone:
        (root/'etc/adjtime').write_text("0.0 0 0.0\n0\nLOCAL\n")
        shutil.copyfile(Path('/usr/share/zoneinfo')/local_zone, root/'etc/localtime')
    shutil.copyfile(kernel, root/'boot/unsplit/kernel')
    shutil.copy2('/bin/busybox', root/'bin/busybox')
    (root/'sbin/init').write_text(INIT)
    (root/'sbin/init').chmod(0o755)
    (root/'usr/lib/systemd/systemd').symlink_to('../../../sbin/init')
    with (source/'system.raw').open('xb') as disk:
        disk.truncate(16 << 30)
    sp.run(['mke2fs', '-q', '-t', 'ext4', '-F', '-b', '4096', '-U', str(image),
            '-d', root, source/'system.raw'], check=True)
    fields = ['unsplit-native-1', str(image), release, 'Debian lab', '16', '0'*64,
              kernel_hash, digest(source/'ramdisk').hex(), digest(source/'system.raw').hex()]
    (source/'manifest').write_text('\n'.join(fields)+'\n')
    return digest(source/'manifest').hex()


def storage(work, ids, esp, *, slow=False, mismatch=False):
    # Use a second disk with a matching wall time but a different RTC
    # convention. Even at offset zero those policies must not be conflated.
    if not slow and not mismatch:
        storage(work, ids, esp, mismatch=True)
    live = work/('mismatch' if mismatch else 'storage')
    live.mkdir()
    shutil.copyfile(work/'vars.fd', live/'vars.fd')
    with (live/'disk.raw').open('xb') as disk:
        disk.truncate(62 << 30)
    part = ids['bound-part']
    sp.run(['sfdisk', '--no-reread', 'disk.raw'], cwd=live, check=True, text=True,
           input=f'label: gpt\nstart=2048,size=524288,type=U,uuid={esp}\n'
                 f'start=526336,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid={part}\n',
           stdout=sp.DEVNULL)
    with (live/'disk.raw').open('r+b') as disk, (work/'esp.fat').open('rb') as fat:
        disk.seek(1 << 20)
        shutil.copyfileobj(fat, disk)
    closed = (int(time.time())+11644473600)*10000000
    registry(live, closed, utc=None if slow or mismatch else 1, bias=-480 if slow else 0)
    policy='L-480' if slow else ('L+000' if mismatch else 'U+000')
    (live/'restart.req').write_text(f"Unsplit-2 {part} {ids['bound-root']} {closed-10000000} {uuid.uuid4().hex} 0100 {policy}\n")
    fixture(live, work/'source', 'setup', restart=live)

    def run(readonly, *, stale=False):
        args=secure_machine(readonly)
        if slow or stale:
            rtc=time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time()+8*3600))
            args.extend(['-rtc','base='+rtc])
        return sp.run(args, cwd=live, stdin=sp.DEVNULL, stdout=sp.PIPE,
                      stderr=sp.STDOUT, check=True, timeout=500 if slow else 150).stdout

    if mismatch:
        data=run(True)
        if (data.count(b'Windows shutdown verified')!=1 or
                b'Windows and Linux disagree about the hardware clock' not in data or
                b'UNSPLIT-STOP root-check' not in data or b'OWNER-ROOT-RUNNING' in data or
                b'UNSPLIT-CLOSED' in data):
            raise RuntimeError('RTC policy mismatch was not refused. '+repr(data[-500:]))
        print('PASS local and UTC mismatch refused on read-only disk', flush=True)
        return
    if not slow:
        data=run(True, stale=True)
        if (b'Restart request expired' not in data or b'Returning to Windows' not in data or
                b'Checking Linux storage' in data or b'STOP' in data):
            raise RuntimeError('Stale restart reached the Linux check. '+repr(data[-500:]))
        print('PASS eight-hour-old restart refused on read-only disk', flush=True)
    start=time.monotonic()
    data = run(False)
    if slow and time.monotonic()-start<305:
        raise RuntimeError('Did not exercise a long root check')
    end = b'UNSPLIT-CLOSED '+digest(live/'restart.req').hex().encode()
    if (data.count(b'Windows shutdown verified') != 3 or b'OWNER-ROOT-RUNNING' not in data or
            data.count(end) != 1 or data.index(end) < data.index(b'OWNER-ROOT-RUNNING') or
            b'STOP' in data or b'Kernel is locked down from EFI Secure Boot' not in data or
            b'secureboot: Secure boot enabled' not in data):
        raise RuntimeError('Signed storage test failed. '+repr(data[-500:]))
    fixture(live, work/'source', 'owner-check')
    print('PASS signed Linux root, clean shutdown, sparse growth and offline ext4 check', flush=True)
    data = run(True)
    if b'Returning to Windows' not in data or b'STOP' in data or b'Checking Linux storage' in data:
        raise RuntimeError('Consumed restart request accepted')
    print('PASS replay refused on read-only disk', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('shim', type=Path)
    parser.add_argument('manager', type=Path)
    parser.add_argument('--slow-local', action='store_true',
                        help='Use a Singapore local RTC and delay the read-only root check by 305 seconds')
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise ValueError('Use an unprivileged disposable builder')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        source = work/'source'
        source.mkdir()
        expected = conversion(source, args.kernel,local_zone='Asia/Singapore' if args.slow_local else None)
        if args.slow_local:
            # This delay lives only inside the private qualification build.
            import protected_boot
            def delayed(root):
                native_template(root)
                path=root/'init'
                script=path.read_text()
                assert script.count('    /bin/e2fsck -fn ')==1
                path.write_text(script.replace('    /bin/e2fsck -fn ','    sleep 305\n    /bin/e2fsck -fn '))
            protected_boot.native_template=delayed
        esp = str(uuid.uuid4())
        ids = prepare(work, source, expected, args.shim, args.manager, str(uuid.uuid4()), esp)
        exercise(work, ids, esp, after_approval=partial(storage,slow=args.slow_local))
