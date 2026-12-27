"""Build a one-boot Windows qualification kit for a disposable OVMF guest.

Only use a trusted lab conversion. The shim pin and temporary MOK are specific
to this test. No host firmware, BitLocker credentials or Windows disk access.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

from protected_boot import binding, unsigned_image
from power_lab import digest as disk_hash, sample
from secure_boot_lab import check_conversion, disposable_signer, secure_machine

INSTALLER = Path(__file__).resolve().parents[1]
SHIM = 'e103c5d02657879f141b086ed703584d28bb9e2721b423333be085ee1b4d397b'
SOURCES = ('Storage', 'MintMedia', 'Firmware', 'Migration', 'Management',
           'Capacity', 'Native', 'Brand', 'RestartRequest', 'ProtectedSetup')


def pin(source, dest, expected, limit):
    if source.is_symlink() or not source.is_file() or not 0 < source.stat().st_size <= limit:
        raise ValueError('Expected a regular test file')
    shutil.copyfile(source, dest)
    with dest.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != expected:
            raise ValueError('Unapproved test component')


def menu_source(esp, root, title):
    esp, root = uuid.UUID(esp), uuid.UUID(root)
    if not esp.int or not root.int or esp == root or not re.fullmatch('[A-Za-z0-9][ A-Za-z0-9._()+-]{0,55}', title):
        raise ValueError('Invalid boot menu identity')
    template = Path(__file__).with_name('protected.cfg').read_text('ascii')
    return (template.replace('@ESP@', str(esp)).replace('@TOKEN@', root.hex)
            .replace('@TITLE@', title))


def sign(work, signer, src, dest):
    key, cert = signer
    subprocess.run(['sbsign', '--key', key, '--cert', cert, '--output',
                    work/dest, work/src], check=True)
    subprocess.run(['sbverify', '--cert', cert, work/dest], check=True)


def signed_menu(work, fields, esp, signer):
    sys.path.insert(0, str(INSTALLER.parent))
    from installer.build import native_menu
    menu = work/'menu.cfg'
    menu.write_text(menu_source(esp, fields[1], fields[3]), encoding='ascii')
    with (work/'direct.efi').open('rb') as src:
        expected = hashlib.file_digest(src, 'sha256').hexdigest()
    checksum = expected+'  /EFI/Unsplit-'+uuid.UUID(fields[1]).hex+'/linux.efi\n'
    native_menu(menu, work/'grub.efi', sbat=Path(__file__).with_name('protected.sbat'),
                checksums=checksum)
    sign(work, signer, 'grub.efi', 'menu.efi')
    (work/'esp').write_text(str(uuid.UUID(esp)), encoding='ascii')


def test_disk(work, part, esp=None, token=None):
    # The paired partition ID alone must never authorize an unencrypted
    # replacement disk. Boot with a private ESP and synthetic NTFS only.
    disk = work/'disk.raw'
    with disk.open('xb') as f:
        f.truncate(390 << 20)
    subprocess.run(['sfdisk', '--no-reread', disk], check=True, text=True,
                   input=('label: gpt\nstart=2048,size=524288,type=U' +
                          (',uuid='+str(uuid.UUID(esp)) if esp else '') +
                          '\nstart=526336,size=262144,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid='
                          + part + '\n'), stdout=subprocess.DEVNULL)
    subprocess.run(['mkfs.vfat', '-C', 'esp.fat', '262144'], cwd=work, check=True)
    subprocess.run(['mmd', '-i', 'esp.fat', '::/EFI', '::/EFI/BOOT'], cwd=work, check=True)
    if esp:
        path = '::/EFI/Unsplit-'+token
        subprocess.run(['mmd', '-i', 'esp.fat', path], cwd=work, check=True)
        subprocess.run(['mcopy', '-i', 'esp.fat', 'direct.efi', path+'/linux.efi'], cwd=work, check=True)
    for src, name in [('shim.efi', 'BOOTX64.EFI'), ('menu.efi' if esp else 'direct.efi', 'grubx64.efi')]:
        subprocess.run(['mcopy', '-i', 'esp.fat', src, '::/EFI/BOOT/'+name], cwd=work, check=True)
    with disk.open('r+b') as f:
        f.seek(1048576)
        for path in (work/'esp.fat', sample(work, None)):
            with path.open('rb') as src:
                shutil.copyfileobj(src, f)
    return disk


def refuse_plaintext(work, part, esp=None, token=None):
    disk = test_disk(work, part, esp, token)
    before = disk_hash(disk)
    shutil.copyfile(work/'approved.fd', work/'vars.fd')
    log = subprocess.run(secure_machine(readonly=True), cwd=work, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=80, check=True).stdout
    if (disk_hash(disk) != before or b'secureboot: Secure boot enabled' not in log or
            b'Kernel is locked down from EFI Secure Boot' not in log or
            b'UNSPLIT-STOP unlock' not in log or b'Checking Linux storage' in log or b'login:' in log):
        raise RuntimeError('Protected boot did not reject the plaintext replacement as expected')
    print('PASS protected boot rejected a plaintext replacement on a read-only disk')


def build(source, digest, shim, part, key_volume, output, variables=None, check_boot=False, esp=None):
    if os.geteuid() == 0:
        raise ValueError('Use an unprivileged disposable builder')
    check_conversion(source, digest)
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work = Path(tmp).resolve()
        # Build only from the exact verified bytes in the private workspace.
        pin(shim, work/'shim.efi', SHIM, 4 << 20)
        pin(source/'manifest', work/'manifest', digest, 1024)
        fields = (work/'manifest').read_text('ascii').splitlines()
        pin(source/'kernel', work/'kernel', fields[6], 63 << 20)
        pin(source/'ramdisk', work/'ramdisk', fields[7], 128 << 20)
        drivers = subprocess.check_output(
            ['bash', '-eo', 'pipefail', '-c',
             'gzip -dc ramdisk | cpio --quiet -i --to-stdout ./load-crypto load-crypto'],
            cwd=work).splitlines()
        if not set((b'/modules/dm-crypt.ko', b'/modules/dm-zero.ko')).issubset(drivers):
            raise ValueError('Use the protected Debian lab conversion with the matching storage modules')
        ids = binding(part, fields[1], key_volume)
        (work/'partition').write_text(ids['bound-part'], encoding='ascii')
        resources = ['partition', 'manifest', 'shim.efi', 'direct.efi']
        with disposable_signer(work, variables=variables) as signer:
            policy = None
            if esp is not None:
                menu_source(esp, fields[1], fields[3])
                policy = signer[0].parent/'policy'
                subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt',
                                'rsa_keygen_bits:3072', '-out', policy.with_suffix('.key')],
                               check=True, stderr=subprocess.DEVNULL)
                subprocess.run(['openssl', 'pkey', '-in', policy.with_suffix('.key'), '-pubout',
                                '-out', policy.with_suffix('.pem')], check=True)
            unsigned_image(work, work/'unsigned.efi', part, key_volume,
                           serial=True, esp=esp, policy=policy)
            sign(work, signer, 'unsigned.efi', 'direct.efi')
            if esp is not None:
                signed_menu(work, fields, esp, signer)
                resources += ['menu.efi', 'esp']
        if check_boot:
            refuse_plaintext(work, ids['bound-part'], esp, ids['bound-root'])
        # Embed the approved files. No command line can supply an EFI payload
        # or substitute a different manifest at the time Windows queues it.
        subprocess.run(['mcs', '-sdk:4.7.2', '-warnaserror', '-platform:x64',
                        '-r:System.Net.Http', '-r:System.Management', '-r:System.Windows.Forms',
                        '-r:System.Drawing', '-out:ProtectedTrial.exe',
                        *['-resource:'+name+','+name for name in resources],
                        INSTALLER.parent/'tests/ProtectedTrial.cs',
                        *[INSTALLER/(s+'.cs') for s in SOURCES]], cwd=work, check=True)
        for name in ('approved.fd', 'ProtectedTrial.exe'):
            (work/name).rename(output/name)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('digest', help='Independent SHA-256 from the trusted conversion')
    p.add_argument('shim', type=Path)
    p.add_argument('part', help='Disposable Windows partition GUID')
    p.add_argument('key_volume', help='FAT volume ID of the test startup-key medium')
    p.add_argument('output', type=Path)
    p.add_argument('--variables', type=Path, help='Private virtual firmware variables from the powered-off fixture')
    p.add_argument('--esp', help='System EFI partition GUID for signed GRUB and TPM enrollment in the lab')
    p.add_argument('--check-boot', action='store_true', help='Test plaintext replacement refusal under KVM')
    build(**vars(p.parse_args()))
