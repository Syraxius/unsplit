"""Exercise local owner approval of a pinned Unsplit chain in private OVMF."""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess as sp
import tempfile
import time
import uuid

from power_lab import digest
from protected_boot import binding, unsigned_image
from protected_lab import INSTALLER, SHIM, SOURCES, pin, sign, signed_menu, menu_source, test_disk
from secure_boot_lab import check_conversion, secure_machine, OVMF

# Matching Debian 13 shim-helpers-amd64-signed (16.1).
MANAGER = '30ea13138310f0819c1d875fcf3a6cdce8a1607cfd7578053a2df894a41630ae'
VENDOR = '605dab50-e046-4300-abb6-3dd810dd8b23'
TEMPLATE = OVMF/'OVMF_VARS_4M.ms.fd'


def compile_kit(work):
    common = ['mcs', '-sdk:4.7.2', '-warnaserror', '-platform:x64',
              '-r:System.Net.Http', '-r:System.Management', '-r:System.Windows.Forms',
              '-r:System.Drawing', *[INSTALLER/(s+'.cs') for s in (*SOURCES, 'OwnerRequest')]]
    tests = INSTALLER.parent/'tests'
    resources = ['partition', 'manifest', 'esp', 'shim.efi', 'manager.efi',
                 'menu.efi', 'direct.efi', 'owner.der']
    sp.run([*common, '-define:OWNER_KEY', '-out:OwnerTrial.exe',
            *['-resource:'+name+','+name for name in resources],
            tests/'ProtectedTrial.cs', tests/'OwnerTrial.cs'], cwd=work, check=True)
    sp.run([*common, '-out:OwnerTests.exe', tests/'OwnerTests.cs'], cwd=work, check=True)
    sp.run(['mono', 'OwnerTests.exe', 'owner.der'], cwd=work, check=True)


def prepare(work, source, expected, shim, manager, part, esp):
    check_conversion(source, expected)
    pin(shim, work/'shim.efi', SHIM, 4 << 20)
    pin(manager, work/'manager.efi', MANAGER, 4 << 20)
    pin(source/'manifest', work/'manifest', expected, 1024)
    fields = (work/'manifest').read_text('ascii').splitlines()
    pin(source/'kernel', work/'kernel', fields[6], 63 << 20)
    pin(source/'ramdisk', work/'ramdisk', fields[7], 128 << 20)
    ids = binding(part, fields[1])
    menu_source(esp, fields[1], fields[3])
    if uuid.UUID(esp) == uuid.UUID(part):
        raise ValueError('The Windows and EFI partitions must be distinct')
    (work/'partition').write_text(ids['bound-part'], encoding='ascii')
    unsigned_image(work, work/'unsigned.efi', part, serial=True)
    # A new key for this exact pair, discarded before the first boot. No
    # private key or pre-enrolled firmware store is delivered to the guest.
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        key, cert = Path(tmp)/'key', Path(tmp)/'cert'
        sp.run(['openssl', 'req', '-x509', '-nodes', '-newkey', 'rsa:3072',
                '-sha256', '-days', '7', '-subj', '/CN=Unsplit lab '+ids['bound-root']+'/',
                '-addext', 'basicConstraints=critical,CA:FALSE', '-addext', 'keyUsage=critical,digitalSignature',
                '-keyout', key, '-out', cert], check=True, stderr=sp.DEVNULL)
        sp.run(['openssl', 'x509', '-in', cert, '-outform', 'DER', '-out', work/'owner.der'], check=True)
        sign(work, (key, cert), 'unsigned.efi', 'direct.efi')
        signed_menu(work, fields, esp, (key, cert))
    compile_kit(work)
    return ids


def variables(work):
    sp.run(['virt-fw-vars', '-i', 'vars.fd', '--output-json', 'state.json'],
           cwd=work, check=True, capture_output=True)
    return {(v['guid'].lower(), v['name']): (v['attr'], bytes.fromhex(v['data']))
            for v in json.loads((work/'state.json').read_text())['variables']}


def request(work, action):
    # Import only the pending writes from the in-memory Windows adapter.
    # MokManager itself must create and subsequently remove the trust entry.
    cert = 'other.der' if action == 'baseline' else 'owner.der'
    operation = 'remove' if action == 'remove' else 'enroll'
    code, *writes = sp.check_output(['mono', 'OwnerTests.exe', cert, operation],
                                   cwd=work, text=True).splitlines()
    entries = [dict(name=n, guid=VENDOR, attr=7, data=d) for n, d in (w.split() for w in writes)]
    names = {'MokNew', 'MokAuth'} if operation == 'enroll' else {'MokDel', 'MokDelAuth'}
    if len(entries) != 2 or {v['name'] for v in entries} != names:
        raise RuntimeError('Unexpected firmware variables')
    (work/'request.json').write_text(json.dumps(dict(version=2, variables=entries)))
    sp.run(['virt-fw-vars', '-i', 'vars.fd', '--set-json', 'request.json', '-o', 'pending.fd'],
           cwd=work, check=True, capture_output=True)
    (work/'pending.fd').replace(work/'vars.fd')
    return code


def boot(work, action, *, interrupt=False):
    code = request(work, action) if action in ('baseline', 'decline', 'enroll', 'remove') else None
    if interrupt:
        name, auth = ('MokNew','MokAuth') if action == 'enroll' else ('MokDel','MokDelAuth')
        before = variables(work)
        proof = before[(VENDOR,auth)]
    args = secure_machine(True)
    if code:
        # The Windows kit keeps approval separate. Shim has only its
        # matching MokManager next to it during an owner change.
        args = [s.replace('file=disk.raw,', 'file=approval.raw,') for s in args]
    log = work/(action+'.log')
    (work/'control').unlink(missing_ok=True)
    with log.open('xb') as out, sp.Popen(args, cwd=work, stdin=sp.DEVNULL,
                                        stdout=out, stderr=out) as proc:
        def wait_for(marker, start=0):
            deadline = time.monotonic()+30
            while True:
                data = log.read_bytes()
                index = data.find(marker, start)
                if index >= 0:
                    return index+len(marker)
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f'{action} failed waiting for {marker!r}')
                time.sleep(.1)

        try:
            if code:
                cursor = wait_for(b'Press any key to perform MOK management')
                with socket.socket(socket.AF_UNIX) as monitor:
                    monitor.settimeout(3)
                    monitor.connect(str(work/'control'))
                    monitor.recv(4096)

                    def press(*keys):
                        for key in keys:
                            monitor.sendall(('sendkey '+key+'\n').encode())
                            time.sleep(.2)

                    press('spc')
                    if interrupt:
                        wait_for(b'Delete MOK' if action == 'remove' else b'Enroll MOK', cursor)
                        proc.kill()
                        proc.wait(10)
                        after = variables(work)
                        if ((VENDOR,name) in after or after.get((VENDOR,auth)) != proof or
                                before.get((VENDOR,'MokList')) != after.get((VENDOR,'MokList'))):
                            raise RuntimeError('Unexpected interrupted owner request')
                        print('PASS interrupted MokManager left only matching authorization',action,flush=True)
                        return
                    if action == 'decline':
                        cursor = wait_for(b'Continue boot', cursor)
                        press('ret')
                        wait_for(b'start_image() returned Not Found', cursor)
                        print('PASS owner approval declined', flush=True)
                        return
                    for marker in (b'Delete MOK' if action == 'remove' else b'Enroll MOK',
                                   b'View key 0', b'Yes'):
                        cursor = wait_for(marker, cursor)
                        if marker == b'View key 0':
                            # Compare the two fingerprint lines printed by shim
                            # 16.1. The builder separately pins files by SHA-256.
                            cert = 'other.der' if action == 'baseline' else 'owner.der'
                            display = sp.check_output(['openssl', 'x509', '-inform', 'DER', '-in',
                                                       cert, '-noout', '-fingerprint', '-sha1'], cwd=work)
                            rows = display.strip().split(b'=')[-1].split(b':')
                            press('ret')
                            cursor = wait_for(b'[Fingerprint]', cursor)
                            cursor = wait_for(b' '.join(rows[:10]), cursor)
                            cursor = wait_for(b' '.join(rows[10:]), cursor)
                            press('ret')
                            cursor = wait_for(b'View key 0', cursor)
                        press('down', 'ret')
                    cursor = wait_for(b'Password:', cursor)
                    press(*code, 'ret')
                    wait_for(b'Reboot', cursor)
                    press('ret')
                if proc.wait(20):
                    raise RuntimeError('MokManager reboot failed')
            elif action == 'approved':
                if proc.wait(90):
                    raise RuntimeError('Signed Linux boot failed')
                data = log.read_bytes()
                if (b'secureboot: Secure boot enabled' not in data or
                        b'Kernel is locked down from EFI Secure Boot' not in data or
                        b'Returning to Windows' not in data or b'UNSPLIT-STOP' in data or
                        b'Checking Linux storage' in data):
                    raise RuntimeError('Expected locked Linux to reject a missing Windows switch request')
            else:
                wait_for(b'Verification failed: (0x1A) Security Violation')
                if b'Linux version ' in log.read_bytes():
                    raise RuntimeError('Untrusted Linux started')
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    print('PASS owner boot', action, flush=True)


def approval_disk(work):
    # Boot a separate approval image with neither a menu nor a Linux payload.
    with (work/'approval.raw').open('xb') as dest:
        dest.truncate(146 << 20)
    sp.run(['sfdisk', '--no-reread', 'approval.raw'], input=b'label: gpt\nstart=2048,size=262144,type=U\n',
           cwd=work, check=True, stdout=sp.DEVNULL)
    sp.run(['mkfs.vfat', '-C', 'approval.fat', '131072'], cwd=work, check=True)
    sp.run(['mmd', '-i', 'approval.fat', '::/EFI', '::/EFI/BOOT'], cwd=work, check=True)
    for src, name in [('shim.efi', 'BOOTX64.EFI'), ('manager.efi', 'mmx64.efi')]:
        sp.run(['mcopy', '-i', 'approval.fat', src, '::/EFI/BOOT/'+name], cwd=work, check=True)
    with (work/'approval.raw').open('r+b') as dest, (work/'approval.fat').open('rb') as fat:
        dest.seek(1 << 20)
        shutil.copyfileobj(fat, dest)


def exercise(work, ids, esp, *, after_approval=None):
    disk = test_disk(work, ids['bound-part'], esp, ids['bound-root'])
    approval_disk(work)
    before = digest(disk)
    shutil.copyfile(TEMPLATE, work/'vars.fd')
    cert = (work/'owner.der').read_bytes()

    def trust():
        state = variables(work)
        factory = {k: v for k, v in state.items() if k[1] in ('PK', 'KEK', 'db', 'dbx')}
        if len(factory) != 4 or any((VENDOR, k) in state for k in ('MokAuth', 'MokNew', 'MokDel', 'MokDelAuth')):
            raise RuntimeError('Missing platform trust or unconsumed owner request')
        return factory, state.get((VENDOR, 'MokList'), (3, b''))

    factory, _ = trust()
    # Keep an unrelated certificate in the store to catch accidental resets.
    sp.run(['openssl', 'req', '-x509', '-nodes', '-newkey', 'rsa:3072',
            '-sha256', '-days', '1', '-subj', '/CN=Unrelated lab owner/',
            '-keyout', os.devnull, '-outform', 'DER', '-out', work/'other.der'],
           check=True, stderr=sp.DEVNULL)
    boot(work, 'baseline')
    keys, original = trust()
    if keys != factory or cert in original[1] or (work/'other.der').read_bytes() not in original[1]:
        raise RuntimeError('Unexpected owner trust baseline')
    boot(work, 'decline')
    if trust() != (factory, original):
        raise RuntimeError('Declining enrollment changed trust')
    boot(work, 'untrusted')
    def interrupt(action):
        # A private snapshot lets us discard the interrupted OVMF instance
        # without ever booting shim on an authorization-only request.
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            clone=Path(tmp)
            for name in ('approval.raw','owner.der','vars.fd','OwnerTests.exe'):
                shutil.copyfile(work/name,clone/name)
            boot(clone,action,interrupt=True)

    interrupt('enroll')
    boot(work, 'enroll')
    keys, approved = trust()
    if (keys != factory or approved[0] != 3 or approved[1].count(cert) != 1 or
            (work/'other.der').read_bytes() not in approved[1]):
        raise RuntimeError('Owner certificate was not enrolled correctly')
    boot(work, 'approved')
    if after_approval:
        after_approval(work, ids, esp)
    interrupt('remove')
    boot(work, 'remove')
    if trust() != (factory, original):
        raise RuntimeError('Owner withdrawal changed unrelated trust')
    boot(work, 'withdrawn')
    if digest(disk) != before:
        raise RuntimeError('The test disk changed')
    print('PASS unchanged PK, KEK, db, dbx and read-only test disk')


def build(source, expected, shim, manager, part, esp, output):
    if os.geteuid() == 0:
        raise ValueError('Use an unprivileged disposable builder')
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work = Path(tmp).resolve()
        ids = prepare(work, source, expected, shim, manager, part, esp)
        exercise(work, ids, esp)
        print('Owner certificate SHA-256', digest(work/'owner.der').hex())
        for name in ('owner.der', 'OwnerTrial.exe'):
            (work/name).rename(output/name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('expected', help='Independent trusted conversion manifest SHA-256')
    parser.add_argument('shim', type=Path)
    parser.add_argument('manager', type=Path, help='Matching signed mmx64.efi')
    parser.add_argument('part', help='Disposable Windows partition GUID')
    parser.add_argument('esp', help='Disposable EFI partition GUID')
    parser.add_argument('output', type=Path)
    build(**vars(parser.parse_args()))
