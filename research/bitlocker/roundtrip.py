"""Exercise the signed unlock scripts on a throwaway Windows data volume.

Run in an isolated, unprivileged build environment. The only allowed inputs
are the synthetic fixture made by this lab and its disposable credential.
The temporary directory contains test secrets. Never publish it.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ISO = HERE.parents[1] / 'installer/iso'
sys.path.insert(0, str(ISO))

from build_guest import binary, copy_modules, native_template
from measured_lab import make_image
from protected_boot import binding, measured_tools
from protected_lab import SHIM, pin, signed_menu
from secure_boot_lab import disposable_signer, secure_machine


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def check_fixture(raw, part, key):
    if (raw.stat().st_size != 512 << 20 or not 0 < key.stat().st_size <= 65536 or
            key.stat().st_uid != os.getuid() or key.stat().st_mode & 0o077):
        raise ValueError('Use the 512 MiB lab disk and a private test key')
    table = json.loads(subprocess.check_output(['sfdisk', '--json', raw.absolute()]))['partitiontable']
    volume, = table['partitions']
    if (table['label'] != 'gpt' or table['unit'] != 'sectors' or table['sectorsize'] != 512 or
            volume['start'] != 2048 or volume['size'] != 1044480 or uuid.UUID(volume['uuid']) != part or
            not part.int or volume['type'].lower() != 'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7'):
        raise ValueError('Unexpected disposable partition layout')
    kind = subprocess.check_output(['blkid', '-p', '-O', str(1 << 20), '-S', str(510 << 20),
                                    '-s', 'TYPE', '-o', 'value', raw.absolute()], text=True)
    if kind.strip().lower() != 'bitlocker':
        raise ValueError('Expected a protected data partition')


def prepare(work, part, kernel, shim, runtime):
    root = work / 'overlay'
    source = work / 'base'
    source.mkdir()
    shutil.copyfile(kernel, source / 'kernel')
    (source / 'ramdisk').touch()
    release = kernel.name.removeprefix('vmlinuz-')
    esp, token = str(uuid.uuid4()), str(uuid.uuid4())
    serial = uuid.uuid4().hex[:8]
    pin(shim, work / 'shim.efi', SHIM, 4 << 20)
    native_template(root)
    measured_tools(root)
    binary(root, 'cryptsetup', shutil.which('cryptsetup'))
    drivers = ['nvme', 'loop', 'ext4', 'ntfs3', 'nls_utf8', 'nls_iso8859-1',
               'ahci', 'sd_mod', 'xhci_pci', 'tpm_tis']
    if runtime:
        (root / 'pcr-runtime').touch()
        drivers.append('efivarfs')
    copy_modules(root, release, drivers)
    base = (root/'load').read_text()
    copy_modules(root, release, drivers + ['dm_crypt', 'dm_zero', 'xts', 'aesni_intel',
                                           'vfat', 'nls_cp437', 'usb_storage'])
    extra = (root/'load').read_text()
    if not extra.startswith(base):
        raise ValueError('Unstable module order')
    (root/'load-crypto').write_text(extra[len(base):])
    (root/'load').write_text(base)
    for name in ('protected-host', 'protected-tpm'):
        shutil.copyfile(ISO / name, root / name)
    for name, value in binding(part, token, serial[:4]+'-'+serial[4:]).items():
        (root / name).write_text(value+'\n')
    (root / 'bound-esp').write_text(esp+'\n')
    shutil.copyfile(HERE / 'roundtrip-init', root / 'init')
    (root / 'init').chmod(0o755)
    with disposable_signer(work) as signer:
        policy = signer[0].parent / 'policy'
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt',
                        'rsa_keygen_bits:3072', '-out', policy.with_suffix('.key')],
                       check=True, stderr=subprocess.DEVNULL)
        subprocess.run(['openssl', 'pkey', '-in', policy.with_suffix('.key'),
                        '-pubout', '-out', policy.with_suffix('.pem')], check=True)
        make_image(work, source, release, 'shim.efi', 'direct', signer, policy)
        subprocess.run(['sbverify', '--cert', signer[1], work/'direct.efi'], check=True)
        signed_menu(work, ['', token, release, 'Unsplit Fixture'], esp, signer)
    shutil.copyfile(work / 'approved.fd', work / 'vars.fd')
    (work / 'vtpm').mkdir()
    return esp, uuid.UUID(token).hex, serial


def disk(work, part, esp, token, serial, raw, key, *, mint_layout=None):
    size, esp_size = (772, 255) if mint_layout else (770, 256)
    with (work/'disk.raw').open('xb') as f:
        f.truncate(size << 20)
    subprocess.run(['sfdisk', '--quiet', '--no-reread', 'disk.raw'], cwd=work, check=True,
                   text=True, input=mint_layout or ('label: gpt\nstart=2048,size=524288,type=U,uuid='+esp+
                                     '\nstart=526336,size=1044480,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid='+part+'\n'))
    base = '::/EFI/Unsplit-'+token
    for cmd in (['mkfs.vfat', '-C', 'esp.fat', str(esp_size*1024)],
                ['mmd', '-i', 'esp.fat', '::/EFI', '::/EFI/BOOT', base],
                ['mcopy', '-i', 'esp.fat', 'shim.efi', '::/EFI/BOOT/BOOTX64.EFI'],
                ['mcopy', '-i', 'esp.fat', 'menu.efi', '::/EFI/BOOT/grubx64.efi'],
                ['mcopy', '-i', 'esp.fat', 'shim.efi', base+'/shimx64.efi'],
                ['mcopy', '-i', 'esp.fat', 'menu.efi', base+'/grubx64.efi'],
                ['mcopy', '-i', 'esp.fat', 'direct.efi', base+'/linux.efi'],
                ['dd', 'if=esp.fat', 'of=disk.raw', 'bs=1M', 'seek=1', 'conv=notrunc', 'status=none'],
                ['dd', 'if='+str(raw), 'of=disk.raw', 'bs=1M', 'skip=1', 'seek=257',
                 'count=510', 'conv=notrunc', 'status=none']):
        subprocess.run(cmd, cwd=work, check=True)
    if key is not None:
        subprocess.run(['mkfs.vfat','-C','-i',serial,'key.fat','65536'],cwd=work,check=True)
        subprocess.run(['mcopy','-i','key.fat',key,'::/startup.bek'],cwd=work,check=True)


def run_guest(work, case, *, readonly, usb, keyboard=None):
    args = secure_machine(readonly=readonly)
    args += ['-smbios', 'type=1,product=UnsplitFixture,serial='+case, '-chardev', 'socket,id=tpmsock,path=tpm.sock',
             '-tpmdev', 'emulator,id=tp,chardev=tpmsock', '-device', 'tpm-tis,tpmdev=tp']
    if usb:
        args += ['-drive', 'file=key.fat,if=none,id=key,format=raw,readonly=on',
                 '-device', 'qemu-xhci,id=usb', '-device', 'usb-storage,bus=usb.0,drive=key']
    if keyboard:
        args += ['-qmp', 'unix:keys,server=on,wait=off']
    sock = work / 'tpm.sock'
    log = work / (case+'.log')
    tpm_dir = 'vtpm'
    if case == 'other-tpm':
        tpm_dir = 'replacement'
        (work/tpm_dir).mkdir()
    with subprocess.Popen(['swtpm', 'socket', '--tpm2', '--tpmstate', 'dir='+tpm_dir, '--ctrl',
                           'type=unixio,path=tpm.sock', '--terminate'], cwd=work) as tpm:
        try:
            for _ in range(100):
                if sock.is_socket():
                    break
                time.sleep(.05)
            if tpm.poll() is not None or not sock.is_socket():
                raise RuntimeError('Virtual TPM unavailable')
            with log.open('xb') as out, subprocess.Popen(
                    args, cwd=work, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT) as guest:
                try:
                    if keyboard:
                        keyboard(log,guest)
                    if guest.wait(timeout=90):
                        raise RuntimeError('Virtual guest failed during '+case)
                finally:
                    if guest.poll() is None:
                        guest.kill()
        finally:
            if tpm.poll() is None:
                tpm.terminate()
            tpm.wait(timeout=5)
            sock.unlink(missing_ok=True)
            (work/'control').unlink(missing_ok=True)
            (work/'keys').unlink(missing_ok=True)
    return log.read_text(errors='replace')


def boot(work, case):
    refused = case in ('missing', 'other-tpm')
    data = run_guest(work, case, readonly=refused, usb=case=='enroll')
    expected = ['secureboot: Secure boot enabled', 'Kernel is locked down from EFI Secure Boot',
                'reboot: Power down']
    if (work/'overlay/pcr-runtime').is_file():
        expected += ['FIXTURE EFI runtime with read-only variables']
    if refused:
        expected += ['FAIL fixture unlock']
        if case == 'missing':
            expected += ['FIXTURE Connect the registered Windows startup key']
        elif 'FIXTURE Connect the registered' in data or 'Failed to unseal secret using TPM2' not in data:
            raise RuntimeError('Missing evidence of TPM refusal')
        if 'PASS fixture' in data or 'FIXTURE TPM unlocked' in data:
            raise RuntimeError('Unexpected access without key')
    else:
        expected += ['FIXTURE Early unlock window closed.']
        if case == 'enroll':
            expected += ['FIXTURE TPM enrollment verified.', 'PASS fixture enroll=yes']
        else:
            expected += ['FIXTURE TPM unlocked the startup credential.', 'PASS fixture enroll=no']
        if 'FAIL fixture' in data:
            raise RuntimeError('Guest failed during '+case)
    if not all(s in data for s in expected):
        raise RuntimeError('Unexpected guest result for '+case)
    print('PASS', case, flush=True)


def return_disk(work, encrypted):
    """Put only the tested data partition back into its original virtual GPT."""
    shutil.copyfile(encrypted, work/'return.raw')
    subprocess.run(['dd', 'if=disk.raw', 'of=return.raw', 'bs=1M', 'skip=257', 'seek=1',
                    'count=510', 'conv=notrunc', 'status=none'], check=True, cwd=work)
    subprocess.run(['qemu-img', 'convert', '-f', 'raw', '-O', 'vhdx', '-o',
                    'subformat=dynamic,block_size=1048576', 'return.raw', 'return.vhdx'], check=True, cwd=work)
    print(digest(work/'return.vhdx'), ' return.vhdx')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work', type=Path)
    parser.add_argument('part', type=uuid.UUID)
    parser.add_argument('--efi-runtime', action='store_true')
    for name in ('kernel', 'shim', 'encrypted', 'key'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if os.geteuid() == 0 or any(p.is_symlink() or not p.is_file() for p in
                               (args.kernel, args.shim, args.encrypted, args.key)):
        raise ValueError('Use regular lab files as an unprivileged user')
    check_fixture(args.encrypted, args.part, args.key)
    work = args.work.absolute()
    work.mkdir(mode=0o700)
    part = str(args.part)
    esp, token, serial = prepare(work, part, args.kernel, args.shim, args.efi_runtime)
    try:
        disk(work, part, esp, token, serial, args.encrypted.absolute(), args.key.absolute())
        before = digest(work/'disk.raw')
        boot(work, 'missing')
        if digest(work/'disk.raw') != before:
            raise RuntimeError('Missing key changed disk')
        boot(work, 'enroll')
    finally:
        (work/'key.fat').unlink(missing_ok=True)
    before = digest(work/'disk.raw')
    boot(work, 'other-tpm')
    if digest(work/'disk.raw') != before:
        raise RuntimeError('Wrong TPM changed disk')
    boot(work, 'resume')
    return_disk(work, args.encrypted)


if __name__ == '__main__':
    main()
