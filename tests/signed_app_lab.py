"""Offline KVM check of an approved lab-only .usboot and its disposable root.

Requires a trusted conversion with default.target set to poweroff.target.
Uses a new GPT/NTFS disk and a private firmware variable store on each run.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'installer/iso'))
from mint_menu import LAST, SETTINGS
from native_lab import fixture
from secure_boot_lab import check_conversion, secure_machine, OVMF
from test_boot_safety import registry


def require(condition, error):
    if not condition:
        raise ValueError(error)


def unpack(profile, expected, work):
    require(profile.is_file() and not profile.is_symlink() and profile.stat().st_size <= 256<<20,
            'Expected a regular lab profile')
    raw = profile.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, 'Wrong lab profile')
    import io
    reader = io.BytesIO(raw)
    require(reader.readline() == b'Unsplit-Boot-1\n' and reader.read(1) == b'\x07', 'Profile format')
    for name in ('direct.efi','manager.efi','manifest','menu.efi','owner.der','pair','shim.efi'):
        require(reader.read(1) == bytes([len(name)]) and reader.read(len(name)) == name.encode(), 'Asset order')
        size = int.from_bytes(reader.read(4), 'little')
        asset = reader.read(size)
        require(size == len(asset) and size > 0, 'Short profile')
        (work/name).write_bytes(asset)
    require(not reader.read(1), 'Extra assets')


def rehearse(source, profile, expected, work):
    require(os.geteuid() != 0, 'Run as a regular KVM user')
    work.mkdir(mode=0o700)
    unpack(profile, expected, work)
    tag, host, esp, kind, digest = (work/'pair').read_text().splitlines()
    require(tag == 'Native-Switch-1' and kind in ('menu','plain'), 'Only unencrypted lab profiles')
    require(all(str(uuid.UUID(id_)) == id_ for id_ in (host,esp)), 'Invalid GUID')
    require((work/'manifest').read_bytes() == (source/'manifest').read_bytes(), 'Different Linux manifest')
    _, size = check_conversion(source, digest)
    image = uuid.UUID((work/'manifest').read_text().splitlines()[1])
    menu = kind == 'menu'
    with (work/'direct.efi').open('rb') as f:
        slot = hashlib.file_digest(f, 'sha256').hexdigest()[:32] if menu else image.hex
    build = digest[:32]
    loc = '::/EFI/Unsplit-'+slot
    state = '::/EFI/Unsplit-State-'+build if menu else loc

    def run(*command, **options):
        sp.run(command, cwd=work, check=True, stdin=sp.DEVNULL if 'input' not in options else None, **options)

    disk = work/'disk.raw'
    with disk.open('xb') as f:
        f.truncate((size+50)<<30)
    table = ('label: gpt\nstart=2048,size=524288,type=U,uuid='+esp+
             '\ntype=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid='+host+'\n')
    run('sfdisk','--no-reread','disk.raw',input=table.encode(),stdout=sp.DEVNULL)
    run('mkfs.vfat','-C','esp.fat','262144')
    run('mmd','-i','esp.fat','::/EFI','::/EFI/BOOT',loc)
    for src, dst in [('shim.efi','::/EFI/BOOT/bootx64.efi'),('menu.efi','::/EFI/BOOT/grubx64.efi'),
                     ('direct.efi',loc+'/linux.efi')]:
        run('mcopy','-i','esp.fat',src,dst)
    run('openssl','x509','-inform','DER','-in','owner.der','-out','owner.pem')
    run('virt-fw-vars','-i',OVMF/'OVMF_VARS_4M.ms.fd','--add-mok',str(uuid.uuid4()),'owner.pem','-o','vars.fd')
    ticks = int((time.time()+11644473600)*10000000)
    registry(work,ticks)
    if menu:
        record = f'Unsplit-Initial-1 {image} {build}\n'
        previous = hashlib.sha256(record.encode()).hexdigest()
        run('mmd','-i','esp.fat',state)
        (work/'last.env').write_bytes(LAST)
        (work/'menu.env').write_bytes(SETTINGS)
        run('mcopy','-i','esp.fat','last.env','menu.env',state+'/')
    else:
        record = f'Unsplit-2 {host} {image.hex} {ticks-10000000} {uuid.uuid4().hex} 0100 U+000\n'
        previous = '0'*64
    (work/'restart.req').write_text(record)
    (work/'closed.dat').write_text(previous+'\n')
    run('mcopy','-i','esp.fat','closed.dat',state+'/closed.dat')
    with disk.open('r+b') as d, (work/'esp.fat').open('rb') as src:
        d.seek(1<<20)
        shutil.copyfileobj(src,d)
    fixture(work,source,'setup',restart=work,app_menu=menu)
    for attempt in range(2 if menu else 1):
        with (work/f'boot-{attempt}.log').open('xb') as log:
            run(*secure_machine(False),stdout=log,stderr=log,timeout=180)
        with disk.open('rb') as f:
            f.seek(1<<20)
            (work/'result.fat').write_bytes(f.read(256<<20))
        run('fsck.fat','-n','result.fat')
        proof = f'proof-{attempt}'
        run('mcopy','-i','result.fat',state+'/closed.dat',proof)
        current = (work/proof).read_text()
        require(len(current)==65 and current.endswith('\n') and current[:-1]!=previous, 'Stale EFI proof')
        check = f'return-{attempt}-check'
        fixture(work,source,check,restart=work,app_menu=menu)
        if menu:
            require('MENU-PROOF '+current in (work/(check+'.log')).read_text(), 'Mismatched shutdown records')
        else:
            require(current == hashlib.sha256(record.encode()).hexdigest()+'\n','Wrong switch')
        previous = current[:-1]
        print('PASS signed',kind,'boot',attempt+1,'and offline NTFS, ext4, EFI and receipt checks')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('profile',type=Path)
    parser.add_argument('expected')
    parser.add_argument('work',type=Path)
    args = parser.parse_args()
    rehearse(args.source.resolve(),args.profile,args.expected,args.work.absolute())
