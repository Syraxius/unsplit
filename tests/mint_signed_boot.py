"""Rehearse a private paired build with a disposable NVMe disk and OVMF.

Inputs must be from the trusted build session. No real disk is attached.
Canonical previews start with the previous preview certificate only.
Other profiles start with the paired Mint module certificate.
"""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'installer/iso'))
from build_guest import tools
from mint_secure import digest, KERNEL_SHA
from mint_package import inspect, verify_pair, FILES
from native_lab import machine
import owner_lab as owner
import mint_modules
from secure_boot_lab import secure_machine


def run(work, *command, **kw):
    return sp.run(command, cwd=work, check=True, stdout=sp.PIPE, **kw).stdout


def system_fixture(root):
    """Small real PID 1 and shutdown, using the isolated lab's systemd."""
    stage=root/'system'
    units=stage/'usr/lib/systemd/system'
    units.mkdir(parents=True)
    stage.chmod(0o755)  # copied over the ext4 root even with a private build umask
    (stage/'etc/systemd').mkdir(parents=True)
    (stage/'etc/os-release').write_text('ID=debian\n')
    (stage/'etc/machine-id').touch()
    (stage/'etc/passwd').write_text('root:x:0:0:root:/root:/bin/sh\n')
    (stage/'etc/group').write_text('root:x:0:\n')
    for binary in ('systemd','systemd-shutdown','systemd-executor'):
        src=Path('/usr/lib/systemd')/binary
        shutil.copy2(src,units.parent/binary)
        deps=run(root,'ldd',src).decode()
        if 'not found' in deps:
            raise ValueError('Missing systemd libraries')
        for lib in re.findall(r'(/\S+)\s+\(0x',deps):
            target=stage/lib[1:]
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(lib,target)
    for name in ('poweroff.target','systemd-poweroff.service','shutdown.target','umount.target','final.target'):
        shutil.copy2(Path('/usr/lib/systemd/system')/name,units/name)
    # Give systemd the same external unmount tool as the installed desktop.
    (stage/'bin').mkdir()
    (stage/'usr/bin').mkdir()
    tools(stage,['umount'])
    (stage/'usr/bin/umount').symlink_to('/bin/umount')
    (units/'default.target').write_text('[Unit]\nDefaultDependencies=no\nRequires=probe.service\n')
    (units/'probe.service').write_text('[Unit]\nDefaultDependencies=no\nSuccessAction=poweroff\n'
                                       'FailureAction=poweroff\n[Service]\nType=oneshot\nExecStart=/probe\n')
    hook=units.parent/'system-shutdown/verify'
    hook.parent.mkdir()
    hook.write_text('#!/bin/sh\necho "SYSTEMD-SHUTDOWN $1" >/dev/ttyS0\n')
    hook.chmod(0o755)


def servicing_fixture(work, source, root):
    from test_boot_safety import registry
    probe=source/'bin/mint-servicing'
    for flag in ('','RebootPending','RebootInProgress','PackagesPending','RebootRequired'):
        folder=work/('test-'+flag)
        folder.mkdir()
        pending=flag=='RebootRequired'
        registry(folder,0,pending,servicing=None if pending else flag)
        path=folder/'SOFTWARE'
        if sp.run([probe,path]).returncode!=int(bool(flag)):
            raise ValueError('Unexpected servicing decision for '+flag)
    clean=work/'test-'/'SOFTWARE'
    shutil.copyfile(clean,root/'SOFTWARE')
    with clean.open('r+b') as hive:
        hive.seek(4)
        hive.write(b'\xff'*4)
    if sp.run([probe,clean]).returncode!=2:
        raise ValueError('Invalid registry accepted')
    print('PASS Windows update and dirty registry checks',flush=True)


def provision(work, inputs, kit, expected, previous=None, kernel_digest=KERNEL_SHA, preview=False, session=False,
              permanent=None):
    if session and (preview or previous):
        raise ValueError('A signed persistent session needs one dedicated kit')
    if preview and previous:
        raise ValueError('A preview is not an update slot')
    info = inspect(work,kit,expected,legacy=previous is None and not (preview or session),preview=preview,
                   session=session,permanent=permanent is not None)
    source = work/'source'
    current = 'Unsplit-'+info[-1]
    if digest(work/'kernel')!=kernel_digest:
        raise ValueError('Wrong current kernel')
    if previous:
        (work/'session').mkdir()
        (work/'session/closed').write_text(info[2]+'\n')
        old = work/'previous'
        old.mkdir()
        prior = inspect(old,*previous)
        verify_pair(work,old)
        if prior[4]==info[4]:
            raise ValueError('The two-kernel rehearsal needs distinct kernel versions')
    root = work/'seed'
    for name in ('dev','proc','sys','mnt','tmp','root'):
        (root/name).mkdir(parents=True)
    for name in ('bin','etc','modules','lib','lib64'):
        shutil.copytree(source/name,root/name,symlinks=True)
    for name in ('profile','load'):
        shutil.copyfile(source/name,root/name)
    if (source/'canonical').is_dir():
        (root/'dkms').mkdir()
        for name in mint_modules.MODULES:
            shutil.copyfile(inputs/name,root/'dkms'/name)
    if session:
        (work/'session').mkdir()
        (work/'session/closed').write_text(info[2]+'\n')
        (work/'session/complete').write_text(info[3]+'\n')
        (work/'session/stop09-fixture.txt').write_text('unmount child filesystem (exit 32)\n')
        system_fixture(root)
        shutil.copyfile(source/'mint-build',root/'mint-build')
        if permanent is not None:
            import hashlib
            servicing_fixture(work,source,root)
            receipt=b'mint-checked '+permanent.read_bytes()
            if hashlib.sha256(receipt).hexdigest()!=(source/'mint-seed').read_text().strip():
                raise ValueError('The fixture receipt must match the signed seed')
            (root/'initial-receipt').write_bytes(receipt)
        (root/'drivers').mkdir()
        for name in mint_modules.MODULES:
            shutil.copyfile(work/name,root/'drivers'/name)
    if preview:
        shutil.copyfile(source/'preview-incident',root/'preview-incident')
        (work/'token').write_text(info[3])
        (work/'layout').write_text((source/'profile').read_text().split('\nfinal_layout=')[1].strip())
        system_fixture(root)
    tools(root,['mkntfs'])
    for name, src in [('init',HERE/'mint-fixture'), ('guest',HERE/'mint-guest'),
                      ('kernel',work/'kernel'), ('timezone','/usr/share/zoneinfo/Asia/Jakarta'),
                      ('mint.img',inputs/'mint.img'), ('nvidia.ko',inputs/'nvidia.ko')]:
        shutil.copyfile(src,root/name)
    if previous:
        (root/'prior').write_text(prior[4]+'\n')
        for name in ('kernel','mint.img','nvidia.ko'):
            shutil.copyfile((old if name=='kernel' else inputs/'old')/name,root/('prior-'+name))
    for name in ('init','guest'):
        (root/name).chmod(0o755)
    run(root,'bash','-eo','pipefail','-c',
        'find . -print0 | cpio --quiet --owner=0:0 -0 -o -H newc >../seed.cpio')
    d = json.loads((inputs/'geometry.json').read_text())
    parts = d['parts']
    if d['sector'] != 512 or not 900<<30 < d['bytes'] < 2<<40 or len(parts) != 6:
        raise ValueError('Expected the paired six-partition geometry')
    gpt = 'label: gpt\nlabel-id: '+str(uuid.UUID(d['id']))+'\n'
    for p in parts:
        gpt += (f"start={int(p['start'])//512},size={int(p['bytes'])//512},"
                f"uuid={uuid.UUID(p['id'])},type={uuid.UUID(p['parttype'])}\n")
    with (work/'disk.raw').open('xb') as out:
        out.truncate(d['bytes'])
    run(work,'sfdisk','--no-reread','disk.raw',input=gpt.encode())
    fixture(work,False)
    esp = parts[0]
    if not (64<<20 <= esp['bytes'] <= 1024<<20 and esp['start'] == 1<<20):
        raise ValueError('Unexpected system partition')
    run(work,'mkfs.vfat','-F32','-C','esp.fat',str(esp['bytes']//1024))
    path = '::/EFI/'+current
    run(work,'mmd','-i','esp.fat','::/EFI','::/EFI/BOOT',path)
    if permanent is not None:
        import mint_menu
        state='::/EFI/Unsplit-State-'+info[5]
        run(work,'mmd','-i','esp.fat',state)
        for name,data in [('last.env',mint_menu.LAST),('menu.env',mint_menu.SETTINGS),
                          ('closed.dat',(source/'mint-seed').read_bytes())]:
            (work/name).write_bytes(data)
            run(work,'mcopy','-i','esp.fat',name,state+'/'+name)
    for src,dst in [('shim.efi','::/EFI/BOOT/BOOTX64.EFI'), ('menu.efi','::/EFI/BOOT/grubx64.efi'),
                    ('direct.efi',path+'/linux.efi')]:
        run(work,'mcopy','-i','esp.fat',src,dst)
    if previous or session:
        versions=[(work,current)]
        if previous:
            versions.append((old,'Unsplit-'+prior[-1]))
        for directory, label in versions:
            target='::/EFI/'+label
            if directory!=work:
                run(work,'mmd','-i','esp.fat',target)
            for dst,src in FILES.items():
                if directory==work and dst=='linux.efi':
                    continue
                run(work,'mcopy','-i','esp.fat',directory/src,target+'/'+dst)
    with (work/'disk.raw').open('r+b') as out, (work/'esp.fat').open('rb') as fat:
        out.seek(esp['start'])
        shutil.copyfileobj(fat,out)
    (work/'mains.asl').write_text('''DefinitionBlock ("", "SSDT", 2, "TEST", "Q35AC", 1) {
      Scope (\\_SB) { Device (ACAD) {
        Name (_HID, "ACPI0003") Name (_PSR, One) Name (_STA, 0x0F)
      } }
    }''')
    run(work,'iasl','mains.asl')


def fixture(work, offline, probe='initial', challenge=''):
    args = machine()
    if offline:
        ix = args.index('file=disk.raw,format=raw,if=none,id=os')
        args[ix] += ',readonly=on'
    arm = bool(challenge) and not offline
    data = run(work,*args,'-smbios','type=1,product=MintFixture',
               '-kernel','kernel','-initrd','seed.cpio','-append',
               f'console=ttyS0 rdinit=/init quiet panic=-1 offline={int(offline)} probe={probe} '
               f'arm={int(arm)} request={challenge}',timeout=180)
    marker = b'PASS-OFFLINE' if offline else b'PASS-ARM' if arm else b'PASS-SEED'
    if marker not in data or b'FAIL-SEED' in data:
        raise RuntimeError('Fixture check failed: '+data[-300:].decode(errors='replace'))
    print(marker.decode(),flush=True)
    return data


def boot_mint(work,release,number=None,challenge='',preview=False):
    args = secure_machine(False)
    if preview:
        # Expose a writable NVMe device. Every changed cluster, including
        # a zero write, must be visible in this fresh copy-on-write layer.
        run(work,'qemu-img','create','-f','qcow2','-F','raw','-b','disk.raw','changes.qcow2')
        args[args.index('file=disk.raw,format=raw,if=none,id=os')]=(
            'file=changes.qcow2,format=qcow2,if=none,id=os,discard=ignore')
    args[args.index('4096')] = '6144'
    (work/'control').unlink(missing_ok=True)
    data = run(work,*args,'-smbios','type=1,product=ROG Zephyrus M16 GU604VI',
               '-acpitable','file=mains.aml',timeout=150)
    label='preview' if preview else release
    if number and f'starting Boot{number:04X} "Unsplit Mint {label}"'.encode() not in data:
        raise RuntimeError('Unexpected firmware boot entry '+repr(data[:650]))
    markers=(b'RAM-ONLY',b'SYSTEMD-SHUTDOWN poweroff') if preview else (
        b'CAPACITY bytes:',b'Mint and Windows storage closed.')
    if (work/'source/canonical').is_dir():
        markers+=(b'CANONICAL-PROBE',)
    menu=(work/'source/mint-seed').is_file()
    if menu:
        markers+=(b'SYSTEMD-SHUTDOWN poweroff',b'Shutdown verified.')
        if b'Save this shutdown code' in data or b'STOP 09' in data:
            raise RuntimeError('Unexpected manual shutdown or stop')
    elif (work/'source/session-nvidia').is_file():
        markers+=(b'SYSTEMD-SHUTDOWN poweroff',b'Save this shutdown code for Windows',)
    for marker in (b'secureboot: Secure boot enabled',b'Kernel is locked down from EFI Secure Boot',
                   b'Mint initramfs-tools device discovery complete',
                   b'NVRM: No NVIDIA GPU found.',b'DRIVER-PROBE',*markers):
        if marker not in data or b'FAIL-GUEST' in data or b'Key was rejected' in data:
            raise RuntimeError('Missing verified boot or driver evidence: '+repr(marker)+' '+repr(data[-560:]))
    if preview:
        spans=json.loads(run(work,'qemu-img','map','--output=json','changes.qcow2'))
        if not spans or any(s['depth']==0 for s in spans) or sum(s['length'] for s in spans)!=(work/'disk.raw').stat().st_size:
            raise RuntimeError('Changes on the disposable NVMe or incomplete write audit')
        print('PASS systemd poweroff, zero changed clusters on writable disposable NVMe',flush=True)
    print('PASS signed Mint, lockdown, read-only efivarfs, NVIDIA probe and '+
          ('RAM overlay' if preview else 'final closure'),flush=True)
    match = re.search(rb'BOOT-PROBE ([a-z0-9.-]+) ([0-9a-f-]{36})',data)
    if not match or (release and match[1].decode()!=release):
        raise RuntimeError('The wrong Mint kernel started')
    offline=fixture(work,True,match[2].decode(),challenge)
    if preview:
        print('PASS temporary write disappeared, receipt and incident preserved',flush=True)
        return
    if number:
        (work/'session/serial').write_bytes(data)
    print('PASS persisted write',match[1].decode(),flush=True)
    return offline


def exercise_menu(work):
    import hashlib
    import mint_menu
    info=(work/'pair').read_text().splitlines()
    state='::/EFI/Unsplit-State-'+info[6]+'/'
    disk='disk.raw@@1048576'
    parent=(work/'source/mint-seed').read_bytes()
    nonces=set()
    for _ in range(2):
        data=boot_mint(work,info[5])
        match=re.search(rb'OFFLINE-RECEIPT (mint-checked Mint-Menu-1 '+info[3].encode()+b' '+
                        info[6].encode()+rb' ([0-9a-f]{32}) '+parent.strip()+rb')\r?\n',data)
        if not match or match[2] in nonces:
            raise RuntimeError('Missing fresh, linked Mint receipt')
        nonces.add(match[2])
        parent=hashlib.sha256(match[1]+b'\n').hexdigest().encode()+b'\n'
        for name,expected in [('closed.dat',parent),('last.env',mint_menu.LAST),('menu.env',mint_menu.SETTINGS)]:
            if run(work,'mtype','-i',disk,state+name)!=expected:
                raise RuntimeError('Unverified post-shutdown '+name)
    print('PASS two successive signed sessions and post-unmount receipts',flush=True)
    run(work,'mcopy','-o','-i',disk,'closed.dat',state+'closed.dat')
    run(work,'qemu-img','create','-f','qcow2','-F','raw','-b','disk.raw','stale.qcow2')
    args=secure_machine(False)
    args[args.index('4096')]='6144'
    args[args.index('file=disk.raw,format=raw,if=none,id=os')]=(
        'file=stale.qcow2,format=qcow2,if=none,id=os,discard=ignore')
    (work/'control').unlink(missing_ok=True)
    data=run(work,*args,'-smbios','type=1,product=ROG Zephyrus M16 GU604VI',
             '-acpitable','file=mains.aml',timeout=150)
    spans=json.loads(run(work,'qemu-img','map','--output=json','stale.qcow2'))
    end=(1<<20)+(work/'esp.fat').stat().st_size
    changed=[s for s in spans if s['depth']==0]
    # The signed image sends early failures to tty0. Check that GRUB armed
    # Mint, no completion was published, and only the ESP received writes.
    run(work,'qemu-img','dd','-f','qcow2','-O','raw','bs=1M','count='+str(end>>20),
        'if=stale.qcow2','of=stopped.raw')
    last=run(work,'mtype','-i','stopped.raw@@1048576',state+'last.env')
    if (b'us_last=waiting\n' not in last or b'BOOT-PROBE' in data or
            not changed or any(s['start']<1<<20 or s['start']+s['length']>end for s in changed)):
        raise RuntimeError('Stale receipt did not stop before data writes: '+repr(data[-550:]))
    print('PASS stale receipt refused, no writes outside EFI',flush=True)


GLOBAL='8be4df61-93ca-11d2-aa0d-00e098032b8c'


def trial(work,directory,esp,action):
    other=work if directory!=work else work/'previous'
    if (work/'source/session-nvidia').is_file():
        other='-'
    serial=work/'session/serial'
    return run(directory,'mono',work/'slots.exe',str(esp['start']),str(esp['bytes']),str(action),
               other,work/'session',serial if serial.exists() else '-')


def queue_version(work, directory, esp, number, preview=False):
    # Export only BootNext and its unregistered entry from in-memory Windows.
    if preview:
        rows=run(work,'mono','slots.exe','preview',str(esp['start']),str(esp['bytes']))
    else:
        rows=trial(work,directory,esp,number)
    entries=[dict(name=n,guid=GLOBAL,attr=7,data=d) for n,d in
             (row.split() for row in rows.decode().splitlines())]
    state=owner.variables(work)
    if ({e['name'] for e in entries}!={f'Boot{number:04X}','BootNext'} or
            any((GLOBAL,e['name']) in state for e in entries)):
        raise RuntimeError('Unexpected pending firmware boot')
    (work/'next.json').write_text(json.dumps(dict(version=2,variables=entries)))
    run(work,'virt-fw-vars','-i','vars.fd','--set-json','next.json','-o','next.fd',stderr=sp.PIPE)
    (work/'next.fd').replace(work/'vars.fd')
    return state.get((GLOBAL,'BootOrder'))


def exercise(work, esp=None, preview=False, baseline_owner=None):
    owner.approval_disk(work)
    run(work,'mcs','-sdk:4.7.2','-platform:x64','-warnaserror','-r:System.Net.Http',
        '-r:System.Management','-r:System.Windows.Forms','-r:System.Drawing',
        *[owner.INSTALLER/(s+'.cs') for s in (*owner.SOURCES,'OwnerRequest')],
        '-out:OwnerTests.exe',HERE/'OwnerTests.cs')
    run(work,'mono','OwnerTests.exe','owner.der')
    canonical = (work/'source/canonical').is_dir()
    driver = (work/'driver.der').read_bytes()
    if canonical != (baseline_owner is not None):
        raise ValueError('Provide a previous preview owner only for the Canonical preview')
    baseline = baseline_owner.read_bytes() if canonical else driver
    if canonical and baseline == driver:
        raise ValueError('The Canonical preview cannot rely on DKMS trust')
    (work/'baseline.der').write_bytes(baseline)
    run(work,'openssl','x509','-inform','DER','-in','baseline.der','-out','baseline.pem')
    run(work,'virt-fw-vars','-i',owner.TEMPLATE,'--add-mok',owner.VENDOR,'baseline.pem',
        '-o','vars.fd',stderr=sp.PIPE)

    def trust():
        state = owner.variables(work)
        db = {k:v for k,v in state.items() if k[1] in ('PK','KEK','db','dbx')}
        if len(db)!=4 or any((owner.VENDOR,key) in state
                             for key in ('MokAuth','MokNew','MokDel','MokDelAuth')):
            raise RuntimeError('Unexpected platform or pending request state')
        mok = state[(owner.VENDOR,'MokList')]
        if canonical and driver in mok[1]:
            raise RuntimeError('Unexpected Mint module key in MOK')
        return db, mok

    cert = (work/'owner.der').read_bytes()
    factory, before = trust()
    if cert in before[1] or before[1].count(baseline)!=1:
        raise RuntimeError('Wrong initial trust')
    owner.boot(work,'untrusted')
    owner.boot(work,'enroll')
    current, approved = trust()
    if current != factory or approved[0]!=3 or any(approved[1].count(x)!=1 for x in (baseline,cert)):
        raise RuntimeError('Unexpected owner approval')
    if (work/'source/mint-seed').is_file():
        exercise_menu(work)
    elif esp:
        # Disable the removable path for the entire BootNext rehearsal.
        # Restore it only for the independent post-withdrawal negative test.
        run(work,'mdel','-i','esp.fat','::/EFI/BOOT/grubx64.efi')
        def sync_esp():
            with (work/'disk.raw').open('r+b') as out, (work/'esp.fat').open('rb') as fat:
                out.seek(esp['start'])
                shutil.copyfileobj(fat,out)
        sync_esp()
        run(work,'mcs','-sdk:4.7.2','-platform:x64','-warnaserror','-define:OWNER_KEY','-r:System.Net.Http',
            '-r:System.Management','-r:System.Windows.Forms','-r:System.Drawing',
            *[owner.INSTALLER/(s+'.cs') for s in (*owner.SOURCES,'OwnerRequest','MintSlots','MintImageAccess','MintSession')],
            '-main:MintSlotTests','-out:slots.exe',*[HERE/(s+'.cs') for s in
                ('MintSlotTests','MintPreview','OwnerTrial','ProtectedTrial')])
        if preview:
            order=queue_version(work,work,esp,256,preview=True)
            folder,=(work/'efi').iterdir()
            for name in FILES:
                run(work,'mcopy','-o','-i','esp.fat',folder/name,'::/EFI/'+folder.name+'/'+name)
            sync_esp()
            boot_mint(work,(work/'release').read_text(),256,preview=True)
            state=owner.variables(work)
            if (GLOBAL,'BootNext') in state or order!=state.get((GLOBAL,'BootOrder')):
                raise RuntimeError('Unexpected preview firmware state')
            print('PASS one-time preview consumed, permanent boot order preserved',flush=True)
        versions=[] if preview else [work/'previous',work,work/'previous']
        if (work/'source/session-nvidia').is_file():
            versions=[work,work]
        for number,version in enumerate(versions,256):
            release=(version/'release').read_text()
            order=queue_version(work,version,esp,number)
            print('Testing',release,flush=True)
            request=work/'session/mint-request'
            record=request.read_text()
            challenge='.'.join(record.split()[2:])
            fixture(work,False,challenge=challenge)
            boot_mint(work,release,number,challenge)
            # The read-only guest has compared the entire ext4 receipt to
            # this exact record. Feed the same bytes into the Windows checker.
            request.unlink()
            (work/'session/closed').write_text('mint-checked '+record)
            trial(work,version,esp,'review')
            print('PASS fresh shutdown capture for Boot%04X'%number,flush=True)
            state=owner.variables(work)
            if (GLOBAL,'BootNext') in state or order!=state.get((GLOBAL,'BootOrder')):
                raise RuntimeError('Unexpected permanent boot order or pending selection')
        run(work,'mcopy','-i','esp.fat','menu.efi','::/EFI/BOOT/grubx64.efi')
        sync_esp()
    else:
        boot_mint(work,None,preview=preview)
    owner.boot(work,'remove')
    current, after = trust()
    if current != factory or after != before:
        raise RuntimeError(f'Withdrawal mismatch. Platform preserved {current == factory}, '
                           f'owner attributes {before[0]}/{after[0]}, lengths {len(before[1])}/{len(after[1])}, '
                           f'driver copies {after[1].count(driver)}, owner copies {after[1].count(cert)}')
    owner.boot(work,'withdrawn')
    if canonical:
        print('PASS Canonical NVIDIA probe without Mint DKMS trust, original driver files preserved')
    print('PASS targeted withdrawal, unchanged driver trust and PK, KEK, db, dbx')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs',type=Path,help='Trusted geometry.json, mint.img and nvidia.ko')
    parser.add_argument('kit',type=Path)
    parser.add_argument('expected',help='independently verified SHA-256 of SHA256SUMS')
    parser.add_argument('--previous',type=Path,help='Previous signed kit, with inputs in old/')
    parser.add_argument('--previous-digest')
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--session',action='store_true')
    parser.add_argument('--menu-ticket',type=Path,help='Exact previous request for a signed recurring session')
    parser.add_argument('--baseline-owner',type=Path,help='Earlier preview public certificate (Canonical preview only)')
    parser.add_argument('--kernel-digest',default=KERNEL_SHA,help='Independently pinned current kernel')
    options = parser.parse_args()
    if bool(options.previous)!=bool(options.previous_digest):
        parser.error('Both previous build and digest are required')
    if os.geteuid()==0:
        parser.error('Use an unprivileged, disposable builder')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        previous=(options.previous.resolve(),options.previous_digest) if options.previous else None
        provision(work,options.inputs.resolve(),options.kit.resolve(),options.expected,previous,options.kernel_digest,options.preview,options.session,options.menu_ticket)
        esp=json.loads((options.inputs/'geometry.json').read_text())['parts'][0] if previous or options.preview or options.session else None
        exercise(work,esp,options.preview,options.baseline_owner)
