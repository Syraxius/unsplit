"""Rehearse a disposable Windows 11 Home VHDX with a real Mint desktop, offline."""
import argparse
from contextlib import chdir
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import uuid

import home_disk as transfer
import home_guest as mint
import lab
from home_disk import require

HERE = Path(__file__).resolve().parent
ESD = 'ca2d2e563b9700f7ba0569c9dc05321b81e1495c52da06861c3dc88ef9ce6eab'
ISO = 'a081ab202cfda17f6924128dbd2de8b63518ac0531bcfe3f1a1b88097c459bd4'


def prepare_pc(esd, *, enterprise=False, oobe=False):
    """Build only fresh, file-backed guests. The Home OOBE image has no
    answer file, lab sign-in, startup probes, or extra firmware trust."""
    require(not (oobe and enterprise), 'Expected Home for OOBE')
    require(mint.digest(esd)==(lab.ISO if enterprise else ESD), 'Unexpected Windows image')
    def write(name, value):
        Path(name).write_text(value, newline='\r\n')
    run = lab.run
    if enterprise:
        run('7z','x','-osetup',esd,'efi/*','boot/*','bootmgr*','sources/boot.wim','sources/install.wim')
        Path('setup/sources/install.wim').rename('install.wim')
    else:
        run('wimextract',esd,'1','/efi','/boot','/bootmgr','/bootmgr.efi','--dest-dir=setup','--no-acls')
        Path('setup/sources').mkdir(exist_ok=True)
        run('wimexport',esd,'3','setup/sources/boot.wim','--boot','--compress=LZX','--threads=6')
        run('wimexport',esd,'4','install.wim','--compress=LZX','--threads=6')
    run('wimsplit','install.wim','install.swm','3200')
    Path('install.wim').unlink()
    Path('setup/OPTDPE.TAG').touch()
    write('setup/audit.xml',(HERE.parents[1]/'windows/native/audit.xml').read_text())
    write('setup-lab.cmd',(HERE/'setup.cmd').read_text())
    write('setup/probe.cmd',r"""@echo off
setlocal
if not exist C:\Unsplit\seed.txt exit /b 1
set /p seed=<C:\Unsplit\seed.txt
if not "%seed%"=="US-WIN-AUTH-LAB" exit /b 1
set "usb="
for %%G in (D E F G H I J K L M N O) do if exist %%G:\OPTD.TAG set "usb=%%G:"
if not defined usb exit /b 1
if not exist %usb%\probe.ps1 exit /b 1
powershell -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File %usb%\probe.ps1 >%usb%\result.log 2>&1
shutdown /s /t 5
""")
    write('winpeshl.ini',r"""[LaunchApps]
%SYSTEMROOT%\System32\cmd.exe, /c X:\Windows\System32\setup-lab.cmd
""")
    if oobe:
        Path('setup/probe.cmd').unlink()
        Path('setup/audit.xml').unlink()
        setup=(HERE/'setup.cmd').read_text()
        before, rest=setup.split('if not exist W:\\Windows\\Panther')
        _, after=rest.split('bcdboot W:')
        write('setup-lab.cmd',before+'bcdboot W:'+after)
    run('wimupdate','setup/sources/boot.wim','2' if enterprise else '1',
        script='add winpeshl.ini /Windows/System32/winpeshl.ini\nadd setup-lab.cmd /Windows/System32/setup-lab.cmd\n')
    run('mkfs.fat','-F32','-n','OPINSTALL','-C','setup.raw',str(7*1024**2))
    split = sorted(Path('.').glob('install*.swm'))
    run('mcopy','-i','setup.raw','-s',*sorted(Path('setup').iterdir()),*split,'::/')
    for item in split:
        item.unlink()
    shutil.rmtree('setup')
    Path('tpm').mkdir()
    sp.run(['openssl','req','-x509','-newkey','rsa:3072','-nodes','-days','2','-keyout',
            'lab.key','-out','lab.pem','-subj','/CN=Unsplit Home Lab/'],check=True,stderr=sp.DEVNULL)
    trust=[] if oobe else ['--add-db',str(uuid.uuid4()),'lab.pem']
    run('virt-fw-vars','-i','/usr/share/OVMF/OVMF_VARS_4M.ms.fd',*trust,'--sb','-o','vars.fd')
    shutil.copyfile('vars.fd','initial.fd')
    with Path('disk.raw').open('xb') as disk:
        disk.truncate(68 << 30)
    lab.boot('setup','setup.raw',home=True)
    require('PASS deploy' in lab.receipt('setup.raw','pe.log'), 'Windows deployment failed')
    Path('setup.raw').unlink()
    if enterprise or oobe:
        return
    lab.token('control.raw')
    write('control.ps1',(HERE/'home-control.ps1').read_text())
    run('mcopy','-i','control.raw','control.ps1','::/probe.ps1')
    lab.boot('control','control.raw',home=True)
    report = lab.receipt('control.raw','result.log')
    require('PASS Windows control' in report and 'Home test TPM protector 0x8031005A' in report
            and 'TPM ready True owned True' in report and 'Windows RE status: Enabled' in ' '.join(report.split()),
            'Unexpected Home configuration')
    print('Home control: Secure Boot, TPM ready, manual protection unavailable (0x8031005A)')


def blank():
    """Build a random GPT in a regular file. No host mounts or loop devices."""
    image = Path('guest.raw')
    with image.open('xb') as disk:
        disk.truncate(22 << 30)
    esp, part, drive = (str(uuid.uuid4()) for _ in range(3))
    Path('ids').write_text('\n'.join([esp,part,drive])+'\n')
    table = f"""label: gpt
label-id: {drive}
start=2048,size=524288,type=U,uuid={esp}
start=526336,size=32768,type=E3C9E316-0B5C-4DB8-817D-F92DF00215AE
start=559104,size=44040192,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid={part}
"""
    lab.run('sfdisk','--quiet','--no-reread',image,script=table)
    with Path('data.ntfs').open('xb') as f:
        f.truncate(21 << 30)
    lab.run('mkntfs','-qQF','-s','512','-p','559104','-H','255','-S','63','-L','LAB-'+part[:8],'data.ntfs')
    Path('marker').write_text(part+'\n')
    lab.run('ntfscp','-f','data.ntfs','marker','/UNSPLIT-DISPOSABLE.txt')
    lab.run('mkfs.vfat','-F32','-C','empty.fat','262144')
    lab.run('mmd','-i','empty.fat','::/EFI','::/EFI/BOOT')
    for name,offset in [('empty.fat',1),('data.ntfs',273)]:
        with open(name,'rb') as src, image.open('r+b') as dst:
            dst.seek(offset << 20)
            while data:=src.read(1 << 20):
                if data.count(0) == len(data):
                    dst.seek(len(data),1)
                else:
                    dst.write(data)
        Path(name).unlink()


def scenario():
    # Separate Windows sessions ensure the replacement actually unlocks a
    # locked disk before the old protector is retired.
    original, replacement = Path('original'), Path('replacement')
    blank()
    transfer.to_windows()
    transfer.windows('create','start',new='first')
    transfer.to_mint()
    mint.build(original)
    mint.install(original)
    mint.boot('enroll','../winpc/first.txt',True)
    mint.stamp(original)
    mint.boot('repeat')
    mint.build(replacement)
    first, second = mint.slot(original), mint.slot(replacement)
    transfer.to_windows()
    transfer.windows('addkey','add','first','second',first)
    transfer.windows('rotate','retire','first','second',first,second)
    transfer.to_mint()
    mint.boot('stale',denied=True)
    mint.install(replacement)
    mint.boot('repair','../winpc/second.txt')
    mint.stamp(replacement)
    mint.boot('paired')
    for work in (original, replacement):
        mint.validate_slot('guest.raw@@1048576', work)
    transfer.to_windows()
    transfer.windows('addlast','add','second','third',second)
    transfer.windows('release','release','second','third',second)
    transfer.to_mint()
    rejected = mint.boot('revoked',denied=True)
    mint.remove_pairings(original,replacement,rejected)
    transfer.to_windows()
    transfer.windows('verify','verify','third',previous=second)
    print('PASS Windows Home data volume, Mint desktop, rotation, re-pair and removal')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('esd', 'iso', 'shim'):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    require(os.geteuid() != 0 and Path('/dev/kvm').exists(), 'Use a regular user with KVM access')
    for path, expected in [(args.esd,ESD),(args.iso,ISO),(args.shim,mint.SHIM)]:
        require(path.is_file() and not path.is_symlink() and mint.digest(path)==expected,
                'Wrong test media')
    esd,iso,shim = (x.resolve() for x in (args.esd,args.iso,args.shim))
    with tempfile.TemporaryDirectory(prefix='home-lab-',dir=Path.cwd()) as work, chdir(work):
        Path('winpc').mkdir()
        Path('mint').mkdir()
        with chdir('winpc'):
            prepare_pc(esd)
        with chdir('mint'):
            lab.run('7z','e',iso,'casper/vmlinuz','casper/filesystem.squashfs')
            lab.run('unsquashfs','-processors','5','-d','modules','filesystem.squashfs',
                    'usr/lib/modules/'+mint.RELEASE)
            (Path('modules')/'lib').symlink_to('usr/lib')
            shutil.copyfile(shim,'shim.efi')
            scenario()


if __name__ == '__main__':
    main()
