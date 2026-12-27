"""Unprivileged, disposable Secure Boot guest. No direct host devices or host firmware."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile
import time
import uuid

from roundtrip import HERE, ISO, digest
import fixture_input
from build_guest import binary
from measured_lab import make_image
from protected_boot import measured_tools
from protected_lab import SHIM, signed_menu
import mint_bitlocker

RELEASE = '6.14.0-37-generic'
pc=Path('../winpc')
disk=Path('guest.raw')


def run(*args,**kwargs):
    sp.run(args,check=True,**kwargs)


def check(disk=disk,*,system=False):
    if os.geteuid() == 0 or Path.cwd().stat().st_mode & 0o077:
        raise ValueError('Use a fresh private lab')
    esp,part,drive = (str(uuid.UUID(x)) for x in Path('ids').read_text().splitlines())
    if (disk.name not in ('guest.raw', 'received.raw') or disk.parent != Path('.') or
            disk.is_symlink() or not disk.is_file() or disk.stat().st_nlink!=1 or
            disk.stat().st_size!=(68 if system else 22)<<30 or (pc/'tpm.sock').exists() or Path('tpm.sock').exists()):
        raise ValueError('Wrong virtual disk or busy TPM')
    layout=json.loads(sp.check_output(['sfdisk','--json',disk]))['partitiontable']
    rows=[(p['start'],p['size'],p['uuid'].lower()) for p in layout['partitions']]
    sizes = [(2048,1048576),(1050624,32768),(1083392,141520896)] if system else [
        (2048,524288),(526336,32768),(559104,44040192)]
    if (layout['label']!='gpt' or layout['id'].lower()!=drive or layout['sectorsize']!=512 or
            [r[:2] for r in rows]!=sizes or rows[0][2]!=esp or rows[2][2]!=part):
        raise ValueError('Test GPT changed')
    return esp,part


def build(work,protector=None):
    esp,part=check(system=protector is not None)
    work.mkdir(mode=0o700)
    root=work/'overlay'
    for name in 'bin dev proc sys run tmp host linux base modules'.split():
        (root/name).mkdir(parents=True)
    shutil.copyfile(ISO/'protected-host',root/'protected-host')
    shutil.copyfile(ISO/'protected-tpm',root/'protected-tpm')
    shutil.copyfile(ISO.parents[1]/'diagnostic/mint-bitlocker',root/'mint-bitlocker')
    if protector is None:
        _,buildid=fixture_input.bind(root,part,desktop_esp=esp)
    else:
        buildid=uuid.uuid4().hex
        (root/'bound-part').write_text(part+'\n')
        (root/'bound-esp').write_text(esp+'\n')
        (root/'mint-build').write_text(buildid+'\n')
        (root/'system-disk').touch()
        (root/'pcr-runtime').touch()
        mint_bitlocker.bind_credential(root,mint_bitlocker.recovery_volume(protector),buildid)
    for name in ('init','observe','shutdown'):
        shutil.copyfile(HERE/('home-'+name),root/name)
        (root/name).chmod(0o755)
    shutil.copy2('/usr/bin/busybox',root/'bin/busybox')
    for name in 'cryptsetup ntfs-3g.probe blockdev blkid e2fsck mke2fs losetup truncate cp mount umount'.split():
        binary(root,name,shutil.which(name))
    measured_tools(root)
    order=[]
    modules='nvme nvme_core dm_crypt dm_zero aesni_intel ntfs3 nls_cp437 nls_iso8859_1 vfat hid_generic usbhid'
    if protector: modules+=' efivarfs'
    for module in modules.split():
        for row in sp.check_output(['modprobe','-d',Path('modules').resolve(),'-S',RELEASE,
                                    '--show-depends',module],text=True).splitlines():
            if row.startswith('builtin '):continue
            path=Path(row.split()[1])
            name='/modules/'+path.name.removesuffix('.zst')
            if name in order:continue
            order.append(name)
            with (root/name[1:]).open('xb') as out:
                run('zstd','-qdc',path,stdout=out)
    (root/'load').write_text('\n'.join(order)+'\n')
    (root/'load-crypto').touch()
    (work/'ramdisk-base').mkdir()
    (work/'ramdisk-base/ramdisk').touch()
    shutil.copyfile('vmlinuz',work/'ramdisk-base/kernel')
    cert=(pc/'lab.pem').resolve()
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        policy=Path(tmp)/'policy'
        run('openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072',
            '-out',policy.with_suffix('.key'),stderr=sp.DEVNULL)
        run('openssl','pkey','-in',policy.with_suffix('.key'),'-pubout','-out',policy.with_suffix('.pem'))
        make_image(work.resolve(),(work/'ramdisk-base').resolve(),RELEASE,'/usr/lib/systemd/boot/efi/systemd-bootx64.efi',
                   'direct',((pc/'lab.key').resolve(),cert),policy)
    run('sbverify','--cert',cert,work/'direct.efi')
    print('PASS signed Mint image',buildid,flush=True)


def install(work):
    esp,_=check()
    name=(work/'overlay/bound-root').read_text().strip()
    base='::/EFI/Unsplit-'+uuid.UUID(name).hex
    volume='guest.raw@@1048576'
    if digest(Path('shim.efi'))!=SHIM: raise ValueError('Unexpected shim')
    signer=((pc/'lab.key').resolve(),(pc/'lab.pem').resolve())
    signed_menu(work.resolve(),['',name,RELEASE,'Mint Desktop'],esp,signer)
    run('mmd','-i',volume,base)
    for item,leaf in [(work/'direct.efi','linux.efi'),(work/'menu.efi','grubx64.efi'),
                      ('shim.efi','shimx64.efi')]:
        run('mcopy','-i',volume,item,base+'/'+leaf)
    run('mcopy','-o','-i',volume,'shim.efi','::/EFI/BOOT/BOOTX64.EFI')
    run('mcopy','-o','-i',volume,work/'menu.efi','::/EFI/BOOT/grubx64.efi')


def boot(case,secret=None,installing=False,*,denied=False,system=False):
    check(system=system)
    if not re.fullmatch('[a-z][a-z0-9-]{1,25}',case) or (denied and (secret or installing)):
        raise ValueError('Invalid guest case')
    if denied:
        before=digest(disk)
    log=Path(case+'.log')
    if secret:
        if (str(secret) not in ('../winpc/first.txt','../winpc/second.txt') or
                Path(secret).is_symlink() or Path(secret).stat().st_mode & 0o077):
            raise ValueError('Expected private lab input')
        fixture_input.password(Path(secret))
    if system and not Path('mint.fd').is_file():
        raise ValueError('Missing Windows BootNext fixture')
    if not Path('mint.fd').exists():
        shutil.copyfile(pc/'initial.fd','mint.fd')
    cmd=['qemu-system-x86_64','-nodefaults','-machine','q35,accel=kvm,smm=on','-cpu','EPYC-Milan-v2',
         '-global','driver=cfi.pflash01,property=secure,value=on','-smp','4,cores=4,sockets=1','-m','7168',
         '-nic','none','-device','VGA','-smbios','type=1,product=UnsplitFixture','-serial','stdio','-display','none',
         '-monitor','none','-no-reboot',
         '-drive','if=pflash,unit=0,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd',
         '-drive','if=pflash,unit=1,format=raw,file=mint.fd',
         '-chardev','socket,id=tpmsock,path=tpm.sock','-tpmdev','emulator,id=tp,chardev=tpmsock',
         '-device','tpm-tis,tpmdev=tp','-drive','file=guest.raw,format=raw,if=none,id=root',
         '-device','nvme,drive=root,serial=UOS-LAB,bootindex=1']
    if system:
        cmd[-1]='nvme,drive=root,serial=UOS-LAB'
    if installing:
        cmd+=['-drive','file=filesystem.squashfs,format=raw,if=virtio,readonly=on']
    if secret: cmd+=['-qmp','unix:keys,server=on,wait=off']
    with sp.Popen(['swtpm','socket','--tpm2','--tpmstate','dir=../winpc/tpm','--ctrl',
                   'type=unixio,path=tpm.sock','--terminate']) as tpm:
        try:
            for _ in range(100):
                if Path("tpm.sock").is_socket(): break
                time.sleep(.05)
            with log.open('xb') as out, sp.Popen(cmd,stdout=out,stderr=sp.STDOUT,stdin=sp.DEVNULL) as guest:
                try:
                    if secret: fixture_input.keyboard('enroll',Path(secret),system=system)(log.resolve(),guest)
                    if guest.wait(timeout=600): raise RuntimeError('Guest failure')
                finally:
                    if guest.poll() is None: guest.kill()
        finally:
            if tpm.poll() is None: tpm.terminate()
            tpm.wait(timeout=5)
            for name in ('tpm.sock','keys'): Path(name).unlink(missing_ok=True)
    data=log.read_bytes()
    if system and (data.count(b'Unsplit awaiting local consent') != int(bool(secret)) or
                   data.count(b'Unsplit masked input ready') != int(bool(secret))):
        raise ValueError('Unexpected local pairing prompt')
    if denied:
        expected=[b'secureboot: Secure boot enabled', b'TPM unlocked the startup credential.',
                  b'Windows stayed locked' if system else b'LAB read-only unlock failed',
                  b'REFUSED stage=read-only', b'reboot: Power down']
        if (any(x not in data for x in expected) or b'PASS ' in data or b'LAB masked entry' in data
                or digest(disk)!=before):
            raise ValueError('Could not prove rejection before any disk write')
        print('PASS stale seal refused and disk byte-identical',flush=True)
        return before
    if secret:
        value=fixture_input.password(Path(secret))
        if value in data or value.replace(b'-',b'') in data: raise ValueError('Password in screen log')
    expected=[b'secureboot: Secure boot enabled',b'Kernel is locked down from EFI Secure Boot',
              b'PASS checked Mint shutdown',b'PASS Mint Cinnamon and Calculator',b'reboot: Power down',
              b'TPM enrollment verified.' if secret else b'TPM unlocked the startup credential.',
              b'PASS installed Mint ext4' if installing else b'PASS previous Mint write']
    if any(x not in data for x in expected) or b'REFUSED' in data or b'FAIL ' in data:
        raise ValueError('Guest did not prove all desktop checks')
    print('PASS',case,flush=True)


def slot(work):
    return uuid.UUID((work/'overlay/bound-root').read_text().strip()).hex


def stamp(work):
    """Pin the opaque TPM file after its first successful, checked boot."""
    check()
    base = '::/EFI/Unsplit-'+slot(work)
    with (work/'seal.sha256').open('x') as output:
        output.write(fat_hash('guest.raw@@1048576', base+'/startup.cred', 131072))


def fat_hash(volume, name, limit=64 << 20):
    with sp.Popen(['mcopy','-i',volume,name,'-'],stdout=sp.PIPE) as proc:
        with proc.stdout as source:
            data = source.read(limit+1)
        if proc.wait() or not 0 < len(data) <= limit:
            raise ValueError('Unexpected EFI fixture file')
    return hashlib.sha256(data).hexdigest()


def validate_slot(volume, work):
    base = '::/EFI/Unsplit-'+slot(work)
    expected = {'linux.efi':digest(work/'direct.efi'), 'grubx64.efi':digest(work/'menu.efi'),
                'shimx64.efi':SHIM, 'startup.cred':(work/'seal.sha256').read_text()}
    items = sp.check_output(['mdir','-a','-b','-i',volume,base],text=True).splitlines()
    if sorted(items) != sorted(base+'/'+name for name in expected):
        raise ValueError('Unknown or missing slot contents')
    for name, wanted in expected.items():
        if fat_hash(volume,base+'/'+name) != wanted:
            raise ValueError('Changed slot contents')
    return base,items


def remove_pairings(first, last, rejected):
    """Lab only. The caller first retires BOTH passwords and proves rejection.
    Edit an isolated ESP copy so a failed preflight cannot remove any files.
    """
    check()
    if slot(first)==slot(last):
        raise ValueError('Expected two different slots')
    if not rejected or rejected != digest(disk):
        raise ValueError('Missing rejection for this disk')
    with tempfile.TemporaryDirectory(dir='.') as tmp:
        volume = Path(tmp)/'remove.fat'
        with disk.open('rb') as src, volume.open('xb') as dst:
            src.seek(1 << 20)
            for _ in range(256):
                dst.write(src.read(1 << 20))
        original = digest(volume)
        files=[validate_slot(volume,work) for work in (first,last)]
        boot='::/EFI/BOOT/'
        if (fat_hash(volume,boot+'grubx64.efi') != digest(last/'menu.efi')
                or fat_hash(volume,boot+'BOOTX64.EFI') != SHIM):
            raise ValueError('Unexpected fallback menu')
        for base,items in files:
            run('mdel','-i',volume,*items)
            run('mrd','-i',volume,base)
        run('mdel','-i',volume,boot+'grubx64.efi',boot+'BOOTX64.EFI')
        entries=sp.check_output(['mdir','-a','-s','-b','-i',volume,'::/EFI'],text=True)
        if any(slot(x) in entries for x in (first,last)) or 'startup.cred' in entries:
            raise ValueError('Pairing entry remains')
        check()
        with disk.open('r+b') as dst, volume.open('rb') as src:
            dst.seek(1 << 20)
            if hashlib.sha256(dst.read(256 << 20)).hexdigest() != original:
                raise ValueError('ESP changed during removal')
            dst.seek(1 << 20)
            shutil.copyfileobj(src,dst)
            dst.flush()
            os.fsync(dst.fileno())
            dst.seek(1 << 20)
            if hashlib.sha256(dst.read(256 << 20)).hexdigest() != digest(volume):
                raise ValueError('ESP removal readback failed')
    print('PASS owned menu and both sealed files removed',flush=True)
