"""Exercise a signed Mint session's storage and shutdown on a tiny lab disk.

The test re-signs a fixture with a separate disposable OVMF key. It uses the
kit's actual kernel, init preflight, storage stack and complete shutdown. The
Windows request and the installed OS are simulated. Never attach host disks.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import uuid

from roundtrip import HERE, check_fixture, digest, disk, return_disk, run_guest
from measured_lab import make_image
from mint_package import inspect
from protected_lab import signed_menu
from secure_boot_lab import disposable_signer
import fixture_input


def geometry(esp, part):
    ident = str(uuid.uuid4())
    data = 'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7'
    parts = [(1,255,esp,'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'),
             (256,1,uuid.uuid4(),'e3c9e316-0b5c-4db8-817d-f92df00215ae'),
             (257,510,part,data),
             (767,1,uuid.uuid4(),'de94bba4-06d1-4d40-a16a-bfd50179d6ac'),
             (768,1,uuid.uuid4(),data), (769,1,uuid.uuid4(),data)]
    gpt = 'label: gpt\nlabel-id: '+ident+'\n'
    proof = ident+'\n'
    for index, (start,size,uid,kind) in enumerate(parts):
        gpt += f'start={start*2048},size={size*2048},uuid={uid},type={kind}\n'
        proof += f'{start*2048} {size*2048} {"replacement" if index==3 else uid} {kind}\n'
    return gpt, hashlib.sha256(proof.encode()).hexdigest()


def prepare(work, part, kit, expected, *, numerical=False):
    esp, windows, _, _, release, build, _ = inspect(work,kit,expected,session=True)
    if not (work/'source/mint-bitlocker').is_file() or (windows != part and not numerical):
        raise ValueError('Use a BitLocker Mint kit built for this disposable volume')
    root = work/'overlay'
    (work/'source').rename(root)
    if numerical:
        if windows == part:
            raise ValueError('The lab password requires a fresh, unrelated test partition')
        esp,build = fixture_input.bind(root,part)
    layout, final = geometry(esp, part)
    serial = (root/'key-volume').read_text().strip().replace('-', '')
    # Keep all fixture changes outside the production builder. Only a lab
    # serial-numbered virtual NVMe is eligible, even before unlocking.
    profile = (root/'profile').read_text()
    if numerical:
        profile = re.sub('^token=.*$', 'token='+uuid.uuid4().hex+uuid.uuid4().hex, profile, flags=re.M)
    for key,value in [('new_uuid',part), ('final_layout',final),
                      ('image_uuid_hash',hashlib.sha256((part+'\n').encode()).hexdigest())]:
        profile = re.sub('^'+key+'=.*$',key+'='+value,profile,flags=re.M)
    (root/'profile').write_text(profile)
    init, _ = (root/'init').read_text().split('\ncheck_files() {')
    init = init.replace('model="ROG Zephyrus M16 GU604VI"','model=UnsplitFixture')
    init = init.replace('on_ac() {\n','on_ac() {\n    [ "$(tr -d " " </sys/class/nvme/nvme0/serial)" = UOS-LAB ] || exit 1\n    return 0\n')
    if 'mint_unlock\n' not in init or 'UOS-LAB' not in init:
        raise ValueError('Unexpected Mint preflight')
    (root/'init').write_text(init+'\n'+(HERE/'mint-roundtrip-init').read_text())
    sp.run(['sh','-n',root/'init'],check=True)
    base = work/'ramdisk-base'
    base.mkdir()
    (base/'ramdisk').touch()
    shutil.copyfile(work/'kernel',base/'kernel')
    # Never reuse the kit's signing identity or measured policy.
    (work/'direct.efi').unlink()
    (work/'menu.efi').unlink()
    with disposable_signer(work) as signer:
        policy = signer[0].parent/'policy'
        sp.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072',
                '-out',policy.with_suffix('.key')], check=True, stderr=sp.DEVNULL)
        sp.run(['openssl','pkey','-in',policy.with_suffix('.key'),'-pubout',
                '-out',policy.with_suffix('.pem')],check=True)
        make_image(work,base,release,'shim.efi','direct',signer,policy)
        signed_menu(work,['',build,release,'Mint Fixture'],esp,signer)
    shutil.copyfile(work/'approved.fd',work/'vars.fd')
    (work/'vtpm').mkdir()
    return esp, build, serial, layout


def boot(work, case, password=None):
    reasons = {'missing':'Connect the registered Windows startup key',
               'cancel':'Fixture pairing canceled.',
               'wrong-password':'LAB read-only unlock failed',
               'bad-request':'Request does not match this build or previous shutdown',
               'lost-seal':'Missing TPM credential for a previous session',
               'partial-seal':'Incomplete startup key enrollment',
               'other-tpm':'Failed to unseal secret using TPM2'}
    denied = case in reasons
    before = digest(work/'disk.raw') if denied else None
    # Leave the synthetic NVMe writable even for refusal tests. An accidental
    # write must be observable. The real startup USB is never attached.
    usb = password is None and case in ('enroll','bad-request','lost-seal','partial-seal')
    keyboard = fixture_input.keyboard(case,password) if password else None
    log = run_guest(work, case, readonly=False, usb=usb, keyboard=keyboard)
    if password:
        fixture_input.check_output(work,case,password,keyboard is not None)
    required = ['secureboot: Secure boot enabled','Kernel is locked down from EFI Secure Boot',
                'Unlocking Windows for read-only checks','reboot: Power down']
    if denied:
        required += [reasons[case], 'Unsplit stopped during']
        # cryptsetup 2.7.5 returns 1 on a wrong BITLK password in batch
        # mode. Require the positive control on this same disk below.
        if case == 'wrong-password' and not re.search(r'LAB read-only unlock failed \([12]\)',log):
            raise RuntimeError('Expected rejection at the read-only BitLocker open')
        if (digest(work/'disk.raw') != before or 'PASS Mint mapped' in log or 'UNSPLIT-CLOSED' in log or
                'TPM enrollment verified.' in log or 'TPM unlocked the startup credential.' in log):
            raise RuntimeError('Unexpected unlock, enrollment or disk change after refusal')
    else:
        required += ['Early unlock window closed.', 'Mint and Windows storage closed.']
        if case == 'enroll':
            required += ['TPM enrollment verified.', 'PASS Mint mapped read/write enroll=yes']
        else:
            required += ['TPM unlocked the startup credential.', 'PASS Mint mapped read/write enroll=no']
        expected = re.findall('EXPECTED-CLOSE ([a-f0-9]{64})',log)
        if (len(expected)!=1 or re.findall('UNSPLIT-CLOSED ([a-f0-9]{64})',log)!=expected or
                'STOP 09' in log or 'Unsplit stopped during' in log):
            raise RuntimeError('Missing or incorrect final close for '+case)
    if any(item not in log for item in required):
        raise RuntimeError('Unexpected Mint boot result for '+case)
    print('PASS Mint',case,flush=True)


def lost_credentials(work, build, password=None):
    # Present the correct enrollment medium with a removed or interrupted
    # credential. Neither case may authorize replacement on a later boot.
    ok = work/'enrolled.raw'
    drive = work/'disk.raw'
    blob = '::/EFI/Unsplit-'+build+'/startup.cred'
    drive.rename(ok)
    try:
        for case in ('lost-seal','partial-seal'):
            shutil.copyfile(ok,drive)
            cmd = ['mdel'] if case=='lost-seal' else ['mren']
            cmd.extend(['-i','disk.raw@@1048576',blob])
            if case=='partial-seal':
                cmd.append(blob+'.new')
            sp.run(cmd,cwd=work,check=True)
            boot(work,case,password)
    finally:
        ok.replace(drive)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work',type=Path)
    parser.add_argument('part',type=uuid.UUID)
    parser.add_argument('kit',type=Path)
    parser.add_argument('expected')
    parser.add_argument('--encrypted',type=Path,required=True)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--key',type=Path)
    inputs.add_argument('--test-password',type=Path,help='Disposable VHDX test file only. Never use a personal key.')
    args = parser.parse_args()
    os.umask(0o077)
    credential = args.key or args.test_password
    if os.geteuid()==0 or any(p.is_symlink() or not p.is_file() for p in (args.encrypted,credential)):
        raise ValueError('Use a private lab fixture as an unprivileged user')
    check_fixture(args.encrypted,args.part,credential)
    if args.test_password:
        fixture_input.password(credential)
    work = args.work.absolute()
    work.mkdir(mode=0o700)
    part = str(args.part)
    esp,build,serial,layout = prepare(work,part,args.kit.absolute(),args.expected,numerical=bool(args.test_password))
    try:
        disk(work,part,esp,build,serial,args.encrypted.absolute(),args.key and args.key.absolute(),mint_layout=layout)
        refusals = ['cancel','wrong-password'] if args.test_password else ['missing']
        for case in refusals+['bad-request','enroll']:
            boot(work,case,args.test_password)
        lost_credentials(work,build,args.test_password)
    finally:
        (work/'key.fat').unlink(missing_ok=True)
    boot(work,'other-tpm',args.test_password)
    boot(work,'resume',args.test_password)
    return_disk(work,args.encrypted)


if __name__ == '__main__':
    main()
