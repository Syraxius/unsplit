"""Exercise the actual setup resources on disposable KVM disks. No host block devices."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'installer'), str(ROOT / 'installer/iso')]
import verify
import debian_trial
import vm


def partition_copy(disk, work):
    """Exercise the offline-partition importer on the installer-created ext4 filesystem."""
    layout = json.loads(subprocess.check_output(['sfdisk', '--json', disk]))['partitiontable']
    if layout['label'] != 'gpt' or layout['unit'] != 'sectors' or layout['sectorsize'] != 512:
        raise ValueError('Unexpected Debian test layout')
    roots = [p for p in layout['partitions']
             if p['type'].lower() in ('0fc63daf-8483-4772-8e79-3d69d8477de4', '4f68bce3-e8cd-4db1-96e7-fbcaf984b709')]
    root, = roots
    start, length = root['start'] * 512, root['size'] * 512
    if start < 1048576 or length < vm.GIB or start + length > disk.stat().st_size:
        raise ValueError('Unexpected Debian partition size')
    snapshot = work / 'snapshot.ext4'
    subprocess.run(['dd', 'if=' + str(disk), 'of=' + str(snapshot), 'bs=4M', 'status=none',
                    'iflag=skip_bytes,count_bytes', 'skip=' + str(start), 'count=' + str(length),
                    'conv=sparse,excl'], check=True)
    if snapshot.stat().st_size != length:
        raise ValueError('Incomplete snapshot')
    dest = work / 'migrated'
    dest.mkdir()
    with snapshot.open('rb') as image:
        original = hashlib.file_digest(image, 'sha256').hexdigest()
        image.seek(0)
        vm.convert_native(image, dest, original, guest=work, partition_gib=16)
        image.seek(0)
        if hashlib.file_digest(image, 'sha256').hexdigest() != original:
            raise ValueError('Partition snapshot changed')
    print('PASS offline ext4 migration, native kernel and unchanged source snapshot', flush=True)


def rehearse(setup, iso, parent, shim=None):
    if os.getuid() == 0 or not os.access('/dev/kvm', os.R_OK | os.W_OK):
        raise ValueError('Use a non-root KVM runner')
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        work = Path(tmp).resolve()
        subprocess.run(['mono', setup.resolve(), '--extract'], cwd=work, check=True)
        subprocess.run(['msiextract', 'Unsplit.msi'], cwd=work, check=True)
        verify.native_resources(work / 'Unsplit', work)
        payload = verify.verify_guest(work / 'iso-copy.py', False)
        for name, encoded in payload.items():
            (work / name).write_bytes(base64.b64decode(encoded, validate=True))
        source = debian_trial.install(iso, work)
        debian_trial.verify(source)
        # Reclaim the zero-filled extents of this stopped disposable guest.
        subprocess.run(['fallocate', '--dig-holes', source / 'system.raw'], check=True)
        target = work / 'converted'
        target.mkdir()
        with (source / 'system.raw').open('rb') as image:
            original = hashlib.file_digest(image, 'sha256').hexdigest()
            image.seek(0)
            manifest = vm.convert_native(image, target, original, guest=work)
            partition_copy(source / 'system.raw', work)
            image.seek(0)
            if hashlib.file_digest(image, 'sha256').hexdigest() != original:
                raise ValueError('Source changed during conversion')
        print('PASS original preserved and native kernel verified', flush=True)
        subprocess.run([sys.executable, '-B', ROOT / 'installer/iso/native_lab.py',
                        target, work / 'native.efi', work / 'cycles'], check=True)
        if shim:
            subprocess.run([sys.executable, '-B', ROOT / 'installer/iso/secure_boot_lab.py',
                            target, manifest, shim, work / 'secure'], check=True)
        print('PASS installer sha256', verify.b.sha(setup))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('setup','iso','scratch'):
        p.add_argument(arg, type=Path)
    p.add_argument('--shim', type=Path, help='Also test Secure Boot with this signed Debian shim in OVMF')
    args = p.parse_args()
    rehearse(args.setup, args.iso, args.scratch, args.shim)
