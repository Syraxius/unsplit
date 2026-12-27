"""Exercise the actual setup resources on disposable KVM disks. No host block devices."""
import argparse
import base64
import hashlib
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


def rehearse(setup, iso, parent):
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
            vm.convert_native(image, target, original, guest=work)
            image.seek(0)
            if hashlib.file_digest(image, 'sha256').hexdigest() != original:
                raise ValueError('Source changed during conversion')
        print('PASS original preserved and native kernel verified', flush=True)
        subprocess.run([sys.executable, '-B', ROOT / 'installer/iso/native_lab.py',
                        target, work / 'native.efi', work / 'cycles'], check=True)
        print('PASS installer sha256', verify.b.sha(setup))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('setup','iso','scratch'):
        p.add_argument(arg, type=Path)
    args = p.parse_args()
    rehearse(args.setup, args.iso, args.scratch)
