"""Offline qualification export, only for a new trusted lab guest (never a custom ISO)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import uuid

GIB=1024**3
CAP=20*GIB


def pinned(receipt):
    if receipt.get('mode')=='installed-vm-rehearsal':
        from debian_trial import SHA256
        return (receipt.get('iso')=='debian-13.8.0-amd64-netinst.iso' and
                receipt.get('sha256')==SHA256)
    pin=json.loads(Path(__file__).with_name('catalog.json').read_text())
    return (receipt.get('mode')=='offline-qualification' and receipt.get('sha256')
            and pin.get(receipt.get('iso'))==receipt['sha256'])


def export(source,dest):
    receipt=json.loads((source/'receipt.json').read_text())
    if receipt.get('capacity_gib')!=20 or not pinned(receipt):
        raise ValueError('Only pinned qualification deployments are eligible.')
    image=source/'system.raw'
    meta=image.lstat()
    if meta.st_size!=CAP or not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1:
        raise ValueError('Invalid lab image')
    check=subprocess.check_output(['/usr/sbin/blkid','-p','-o','export',image],text=True)
    if ('TYPE=ext4' not in check.splitlines() or
            'UUID='+str(uuid.UUID(receipt['uuid'])) not in check.splitlines()):
        raise ValueError('Image mismatch')
    subprocess.run(['/usr/sbin/e2fsck','-fn',image],check=True)
    dest.mkdir(mode=0o700)
    # A lab copy of the known guest is the only input to debugfs.
    subprocess.run(['/usr/sbin/debugfs','-R','rdump /boot/unsplit .', image.resolve()],
                   cwd=dest,check=True)
    assets=dest/'unsplit'
    for item in assets.iterdir():
        if (item.is_symlink() or not item.is_file() or item.stat().st_size>64*1024**2
                or not re.fullmatch('[a-zA-Z0-9_.+-]+',item.name)):
            raise ValueError('Unexpected boot asset')
    modules=(assets/'load').read_text().splitlines()
    if not modules or not all(re.fullmatch(r'[a-zA-Z0-9_+-]+\.ko(?:\.(?:zst|xz|gz))?',m)
                              and (assets/m).is_file() for m in modules):
        raise ValueError('Missing boot modules')
    receipt['assets']={item.name:hashlib.sha256(item.read_bytes()).hexdigest()
                       for item in assets.iterdir()}
    (dest/'metadata.json').write_text(json.dumps(receipt,indent=2))


def transfer(source,target):
    # Windows must have created a fresh, empty NTFS sparse file first.
    if not (source/'receipt.json').is_file() or target.name!='system.raw':
        raise ValueError('Missing receipt or destination')
    receipt=json.loads((source/'receipt.json').read_text())
    if receipt.get('mode')!='offline-qualification' or not pinned(receipt):
        raise ValueError('VM conversions must stay in the simulator.')
    if shutil.disk_usage(target.parent).free < CAP+43*GIB:
        raise ValueError('Insufficient Windows reserve')
    h=hashlib.sha256()
    with (source/'system.raw').open('rb') as src, os.fdopen(
            os.open(target,os.O_NOFOLLOW|os.O_WRONLY),'wb',buffering=0) as dst:
        s=os.fstat(dst.fileno())
        if (not stat.S_ISREG(s.st_mode) or s.st_size!=0 or s.st_nlink!=1
                or os.fstat(src.fileno()).st_size!=CAP):
            raise ValueError('Unsafe destination')
        zero=bytes(1024**2)
        for i in range(CAP//len(zero)):
            data=src.read(len(zero))
            if len(data)!=len(zero):
                raise ValueError('Image truncated')
            h.update(data)
            if data==zero:
                dst.seek(len(zero),os.SEEK_CUR)
            elif dst.write(data)!=len(data):
                raise OSError('Short write')
        dst.truncate(CAP)
        os.fsync(dst.fileno())
    with (target.parent/'transfer.sha256').open('x') as digest:
        digest.write(h.hexdigest()+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('dest',type=Path)
    parser.add_argument('--transfer',action='store_true')
    args=parser.parse_args()
    (transfer if args.transfer else export)(args.source,args.dest)
