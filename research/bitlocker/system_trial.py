"""Exercise the signed recovery-ID profile on a disposable, encrypted Windows C:."""
import argparse
from contextlib import chdir
from pathlib import Path
import os
import re
import shutil
import socket
import subprocess as sp
import tempfile
import time
import uuid
import json

import fixture_input
import home
import home_guest as mint
import home_disk as transfer
from home_disk import require, regular
import lab
import mint_bitlocker
from owner_lab import MANAGER, SOURCES, INSTALLER

HERE=Path(__file__).resolve().parent
pc=mint.pc
original=Path('original')
replacement=Path('replacement')
ZERO=str(uuid.UUID(int=0))
STAGES=('create','stage','add','upgrade','retire','confirm','remove','clean','verify','recovery')


def identity(name):
    path=pc/(name+'.id')
    require(regular(path) and not path.stat().st_mode & 0o077,'Expected private synthetic ID')
    ident=path.read_text('ascii')
    require(str(uuid.UUID(ident))==ident and ident!=ZERO,'Invalid test ID')
    return ident


def initialize():
    transfer.private()
    disk=pc/'disk.raw'
    require(regular(disk) and disk.stat().st_size==68<<30 and not mint.disk.exists(),'Expected fresh disk')
    table=json.loads(sp.check_output(['sfdisk','--json',disk]))['partitiontable']
    ids=[table['partitions'][i]['uuid'].lower() for i in (0,2)]+[table['id'].lower()]
    require(len(set(ids))==3 and all(uuid.UUID(x).int for x in ids),'Invalid GPT')
    with Path('ids').open('x') as target:
        target.write('\n'.join(ids)+'\n')
    disk.rename(mint.disk)
    mint.check(system=True)


def build(work,name):
    transfer.private()
    require((work,name) in ((original,'first'),(replacement,'second')),'Invalid Mint version')
    mint.build(work,identity(name))
    signer=((pc/'lab.key').resolve(),(pc/'lab.pem').resolve())
    mint.signed_menu(work.resolve(),['',mint.slot(work),mint.RELEASE,'Mint Desktop'],
                     mint.check(system=True)[0],signer)


def adapter(work,stage,dest):
    esp,part,drive=Path('ids').read_text().splitlines()
    volume=(work/'overlay/key-volume').read_text().strip()
    require(mint_bitlocker.uses_recovery(volume) and mint.digest(Path('shim.efi'))==mint.SHIM and
            mint.digest(Path('manager.efi'))==MANAGER,'Wrong signed artifacts')
    require(volume==mint_bitlocker.recovery_volume(identity('first' if work==original else 'second')),
            'Recovery ID mismatch')
    # The fixture uses a generated identity in place of a physical ASUS installation.
    info=(mint_bitlocker.version(volume),esp,part,str(uuid.uuid5(uuid.UUID(part),'Mint')),
          mint.digest(Path('ids')),mint.RELEASE,mint.slot(work),mint.digest(work/'direct.efi')[:32])
    files={'linux':work/'direct.efi','shim':'shim.efi','menu':work/'menu.efi',
           'manager':'manager.efi','cert':pc/'lab.pem'}
    with tempfile.TemporaryDirectory() as tmp:
        for name,value in [('pair','\n'.join(info)+'\n'),('disk',drive),('phase',stage)]:
            files[name]=Path(tmp)/name
            files[name].write_text(value,encoding='ascii')
        root=INSTALLER.parent/'tests'
        sp.run(['mcs','-sdk:4.7.2','-platform:x64','-warnaserror','-define:OWNER_KEY','-r:System.Net.Http',
                '-r:System.Management','-r:System.Windows.Forms','-r:System.Drawing',
                *[INSTALLER/(s+'.cs') for s in (*SOURCES,'OwnerRequest','MintSlots','MintImageAccess','MintSession')],
                *[root/(s+'.cs') for s in ('MintPreview','OwnerTrial','ProtectedTrial')],
                HERE/'SystemTrial.cs','-main:SystemTrial','-out:'+str(dest),
                *[f'-resource:{p},{n}' for n,p in files.items()]],check=True)


def extract(image,name):
    for suffix in ('id','txt'):
        item=name+'.'+suffix
        require(not Path(item).exists(),'Test output already exists')
        lab.run('mcopy','-i',image,'::/'+item,item)
        Path(item).chmod(0o600)
    fixture_input.password(Path(name+'.txt'))


def recover(guest):
    """Use only the lab's spare protector, on a new virtual TPM and a disk snapshot."""
    require(Path.cwd().name=='winpc' and regular(Path('reserve.txt')) and
            not Path('reserve.txt').stat().st_mode & 0o077,'Expected a synthetic recovery fixture')
    ident=identity('reserve').split('-')[0].upper()
    deadline=time.monotonic()+90
    while not Path('keys').is_socket():
        require(time.monotonic()<deadline and guest.poll() is None,'Missing recovery display')
        time.sleep(.1)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect('keys')
        with sock.makefile('rb') as reader:
            def send(command,**arguments):
                sock.sendall(json.dumps({'execute':command,'arguments':arguments}).encode()+b'\n')
                while True:
                    reply=json.loads(reader.readline())
                    if 'return' in reply: return
                    require('event' in reply,'Recovery display unavailable')
            require('QMP' in json.loads(reader.readline()),'Wrong guest endpoint')
            send('qmp_capabilities')
            # Examine only the pre-input challenge. Never save keystrokes or
            # capture the screen after submitting any part of the test value.
            while True:
                time.sleep(2)
                require(guest.poll() is None and time.monotonic()<deadline,'Missing matching recovery screen')
                with tempfile.TemporaryDirectory() as tmp:
                    shot=Path(tmp)/'challenge.ppm'
                    send('screendump',filename=str(shot))
                    data=sp.check_output(['tesseract',shot,'stdout','--psm','6'],
                                         stderr=sp.DEVNULL,text=True).upper()
                if challenge(data,ident): break
            print('PASS Windows recovery screen and matching key ID',flush=True)
            for key in [*fixture_input.password(Path('reserve.txt')).decode().replace('-',''),'ret']:
                send('send-key',keys=[{'type':'qcode','data':key}],**{'hold-time':40})
                time.sleep(.12)


def challenge(data,ident):
    return bool(re.fullmatch('[0-9A-F]{8}',ident) and 'RECOVERY' in data and 'KEY' in data and
                re.search(r'\b'+ident+r'\b',data))


def windows(case,stage,work=None):
    transfer.private()
    require(stage in STAGES and re.fullmatch('[a-z][a-z0-9-]{1,25}',case),'Invalid stage')
    require(work in ((None,) if stage in ('create','verify','recovery') else (original,replacement)),'Invalid slot')
    mint.check(system=True)
    esp,part,drive=Path('ids').read_text().splitlines()
    need=stage not in ('create','stage')
    previous=mint.slot(original if stage in ('add','upgrade') else replacement) if need else ''
    target=mint.slot(replacement) if stage=='upgrade' else ''
    require(not target or target!=previous,'Repeated slot')
    program=pc/'SystemTrial.exe'
    if work:
        adapter(work,stage,program)
    text=(HERE/'system-volume.ps1').read_text()
    for key,value in [('PART',part),('DRIVE',drive),('STAGE',stage),('PREVIOUS',previous),
                      ('NEXT',target),('PROGRAM',mint.digest(program) if work else ''),
                      ('FIRST',identity('first') if stage!='create' else ZERO),
                      ('SECOND',identity('second') if stage not in ('create','stage','add') else ZERO),
                      ('RESERVE',identity('reserve') if stage!='create' else ZERO)]:
        require('@'+key+'@' in text,'Changed fixture template')
        text=text.replace('@'+key+'@',value)
    require(not (pc/'disk.raw').exists(),'Unexpected second Windows drive')
    mint.disk.rename(pc/'disk.raw')
    try:
        with chdir(pc):
            usb=case+'.raw'
            lab.token(usb)
            Path('probe.ps1').write_text(text,newline='\r\n')
            lab.run('mcopy','-i',usb,'probe.ps1','::/')
            if work:
                lab.run('mcopy','-i',usb,program.name,'::/')
            lab.boot('system-'+case,usb,home=True,recovery=recover if stage=='recovery' else None)
            report=lab.receipt(usb,'result.log')
            require(not re.search(r'\d{6}(?:-?\d{6}){7}',report) and 'STOP' not in report and
                    'PASS Windows system '+stage in report and
                    (not need or 'PASS Windows NTFS scan and Mint receipt' in report),
                    'Check the private Windows receipt for '+case)
            if stage=='create':
                extract(usb,'reserve')
                extract(usb,'first')
            if stage=='add':
                extract(usb,'second')
            Path(usb).unlink()
            print('PASS Windows',case,flush=True)
    finally:
        if not (pc/'tpm.sock').exists():
            (pc/'disk.raw').rename(mint.disk)
    mint.check(system=True)
    if stage in ('stage','upgrade'):
        shutil.copyfile(pc/'vars.fd',work/'armed.fd')


def linux(work,case,*,name=None,install=False,deny=False):
    transfer.private()
    require(work in (original,replacement) and (name is None or
            (name=='first' if work==original else name=='second')), 'Invalid fixture input')
    require(not install or name=='first','Unexpected installation media')
    # Replay BootNext only inside the isolated firmware copy. Never edit BootOrder.
    shutil.copyfile(work/'armed.fd','mint.fd')
    secret=str(pc/(name+'.txt')) if name else None
    mint.boot(case,secret,install,system=True,denied=deny)
    if not deny:
        require(b'PASS Windows system files on encrypted host' in Path(case+'.log').read_bytes(),
                'Missing proof of system volume')
    if name:
        shutil.copyfile('mint.fd',pc/'vars.fd')


def check_efi():
    mint.check(system=True)
    volume='guest.raw@@1048576'
    names=sp.check_output(['mdir','-a','-b','-i',volume,'::/EFI'],text=True).splitlines()
    require(not any('unsplit' in path.lower() for path in names),'Unremoved test slot')
    return mint.fat_hash(volume,'::/EFI/Microsoft/Boot/bootmgfw.efi')


def finish():
    # Recovery uses a Windows-only test password, never the Mint prompt.
    windows('recovery','recovery')
    windows('cleanfirst','clean',original)
    windows('cleansecond','clean',replacement)
    windows('final','verify')


def scenario():
    initialize()
    windows('create','create')
    baseline=check_efi()
    build(original,'first')
    windows('stage','stage',original)
    linux(original,'firstboot',name='first',install=True)
    linux(original,'repeat')
    windows('add','add',original)
    build(replacement,'second')
    windows('upgrade','upgrade',replacement)
    linux(replacement,'newboot',name='second')
    linux(replacement,'newrepeat')
    windows('retire','retire',original)
    linux(original,'revoked',deny=True)
    windows('confirm','confirm',replacement)
    windows('remove','remove',replacement)
    linux(replacement,'retired',deny=True)
    finish()
    require(check_efi()==baseline,'Windows boot manager changed')
    print('PASS protected system volume, both versions retired, Windows boot manager preserved')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('windows','mint','shim','manager'):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    require(os.geteuid()!=0 and Path('/dev/kvm').exists(),'Use a regular user with KVM access')
    require(shutil.which('tesseract'),'Tesseract with English data required for recovery')
    media=[args.windows,args.mint,args.shim,args.manager]
    for path,expected in zip(media,[lab.ISO,home.ISO,mint.SHIM,MANAGER]):
        require(path.is_file() and not path.is_symlink() and mint.digest(path)==expected,'Unexpected lab media')
    windows_iso,mint_iso,shim,manager=(p.resolve() for p in media)
    with tempfile.TemporaryDirectory(prefix='system-',dir=Path.cwd()) as work,chdir(work):
        Path('winpc').mkdir()
        Path('mint').mkdir()
        with chdir('winpc'):
            home.prepare_pc(windows_iso,enterprise=True)
        with chdir('mint'):
            lab.run('7z','e',mint_iso,'casper/vmlinuz','casper/filesystem.squashfs')
            lab.run('unsquashfs','-processors','5','-d','modules','filesystem.squashfs',
                    'usr/lib/modules/'+mint.RELEASE)
            (Path('modules')/'lib').symlink_to('usr/lib')
            shutil.copyfile(shim,'shim.efi')
            shutil.copyfile(manager,'manager.efi')
            scenario()


if __name__=='__main__':
    main()
