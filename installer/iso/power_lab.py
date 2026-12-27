"""Compare hibernation signals on temporary NTFS files. Never authorizes writes."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').digest()


def sample(root, data):
    # Use only fresh regular files, never an operator-provided block device.
    volume = root / 'ntfs.raw'
    with volume.open('xb') as f:
        f.truncate(128 << 20)
    subprocess.run(['mkntfs', '-FQ', volume], check=True, capture_output=True)
    if data is not None:
        header = root / 'header'
        header.write_bytes(data)
        subprocess.run(['ntfscp', '-f', volume, header, '/hiberfil.sys'], check=True)
    return volume


def compare(volume, present):
    before = digest(volume)
    info = subprocess.check_output(['ntfsinfo', '-m', volume], env={**os.environ, 'LC_ALL': 'C'})
    clean = bool(re.search(rb'Volume Flags:[ \t]+0x0000[ \t]*$', info, re.M))
    ro, rw = (subprocess.run(['ntfs-3g.probe', mode, volume], capture_output=True).returncode
              for mode in ('--readonly', '--readwrite'))
    # We know exactly which fixtures have a file. A read error is never absence.
    page = subprocess.check_output(['ntfscat', volume, '/hiberfil.sys'])[:4096] if present else None
    if digest(volume) != before:
        raise RuntimeError('The probes modified the fixture')
    return clean, ro, rw, clean and not ro and not rw and page in (None, bytes(4096))


def main():
    if os.geteuid() == 0:
        raise PermissionError('Run as an ordinary user')
    for name, data, expected_rw, candidate in [
            ('absent', None, 0, True),
            ('zero', bytes(8192), 0, True),
            ('hibr', b'hibr' + bytes(8188), 14, False),
            ('HIBR', b'HIBR' + bytes(8188), 14, False),
            ('wake', b'wake' + bytes(8188), 0, False),
            ('WAKE', b'WAKE' + bytes(8188), 0, False),
            ('junk', b'junk' + bytes(8188), 0, False),
            ('late-byte', bytes(4095) + b'X' + bytes(4096), 0, False),
            ('short', bytes(2), 14, False)]:
        with tempfile.TemporaryDirectory() as tmp:
            result = compare(sample(Path(tmp), data), data is not None)
        print(name, 'flags-clean=%s ro=%d rw=%d candidate=%s' % result)
        if result != (True, 0, expected_rw, candidate):
            raise RuntimeError('Unexpected probe behavior for ' + name)
    print('PASS unchanged NTFS fixtures. A candidate still needs Windows resume testing.')


if __name__ == '__main__':
    main()
