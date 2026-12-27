"""Test a dummy TPM credential through signed shim. No Windows or physical TPM."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from build_guest import tools
from protected_boot import measured_tools
from secure_boot_lab import check_conversion, disposable_signer, secure_machine
from vm import preflight


def make_image(work, source, release, shim, name, signer, policy):
    root = work / 'overlay'
    (root / 'case').write_text(name + '\n')
    with (work / 'ramdisk').open('wb') as out:
        out.write((source / 'ramdisk').read_bytes())
        subprocess.run(['bash', '-eo', 'pipefail', '-c',
                        'find . -print0 | cpio --quiet --null --owner=0:0 -o -H newc | gzip -1'],
                       cwd=root, stdout=out, check=True)
    key, cert = signer
    cmdline = 'console=ttyS0 loglevel=7 panic=-1 rdinit=/init'
    if (root / 'pcr-runtime').is_file():
        cmdline += ' module.sig_enforce=1'
    elif (root / 'pcr-phase').is_file():
        cmdline += ' efi=noruntime'
    image = name + '.efi'
    subprocess.run(['ukify', 'build', '--config=/dev/null', '--no-sign-kernel',
                    '--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub',
                    '--linux', source / 'kernel', '--initrd', 'ramdisk',
                    '--cmdline', cmdline,
                    '--uname', release, '--os-release=ID=unsplit',
                    '--pcr-private-key', policy.with_suffix('.key'),
                    '--pcr-public-key', policy.with_suffix('.pem'),
                    '--pcr-banks=sha256', '--phases=enter-initrd',
                    '--secureboot-private-key', key, '--secureboot-certificate', cert,
                    '--output', image], cwd=work, check=True)
    fat = name + '.fat'
    for cmd in (['mkfs.vfat', '-C', fat, '65536'],
                ['mmd', '-i', fat, '::/EFI', '::/EFI/BOOT'],
                ['mcopy', '-i', fat, shim, '::/EFI/BOOT/BOOTX64.EFI'],
                ['mcopy', '-i', fat, image, '::/EFI/BOOT/grubx64.efi']):
        subprocess.run(cmd, cwd=work, check=True)


def prepare(work, source, release, shim, module, libraries):
    root = work / 'overlay'
    (root / 'bin').mkdir(parents=True)
    (root / 'lib').mkdir()
    if module is None:
        measured_tools(root)
    else:
        tools(root, ['systemd-creds', 'systemd-pcrextend'])
        for lib in libraries.glob('libtss2-*.so.?'):
            shutil.copyfile(lib, root / 'lib' / lib.name)
        shutil.copyfile(module, root / 'efivarfs.ko')
    shutil.copyfile(Path(__file__).with_name('measured-init'), root / 'init')
    (root / 'init').chmod(0o755)
    with disposable_signer(work) as signer:
        keys = signer[0].parent
        for name in ('approved', 'independent'):
            policy = keys / name
            subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt',
                            'rsa_keygen_bits:3072', '-out', policy.with_suffix('.key')],
                           check=True, stderr=subprocess.DEVNULL)
            subprocess.run(['openssl', 'pkey', '-in', policy.with_suffix('.key'),
                            '-pubout', '-out', policy.with_suffix('.pem')], check=True)
        for name in ('enroll', 'other', 'upgrade'):
            policy = keys / ('independent' if name == 'other' else 'approved')
            make_image(work, source, release, shim, name, signer, policy)
    shutil.copyfile(work / 'approved.fd', work / 'vars.fd')
    (work / 'vtpm').mkdir()
    with (work / 'token.raw').open('xb') as f:
        f.truncate(8 << 20)


def verify_result(name, log):
    required = ['secureboot: Secure boot enabled', 'Kernel is locked down from EFI Secure Boot']
    if name == 'other':
        expected = ['PASS independent policy refused']
    elif name in ('enroll', 'upgrade'):
        expected = ['PASS ' + name + ' correct dummy token', 'PASS late request refused']
    else:
        raise ValueError('Unknown test')
    actual = [s for s in log.splitlines() if s.startswith('PASS ')]
    if ('FAIL-TPM' in log or not all(s in log for s in required) or actual != expected
            or 'reboot: Power down' not in log):
        raise RuntimeError('Unexpected credential test result for ' + name)


def run(work, name):
    args = secure_machine(readonly=True)
    drive = args.index('file=disk.raw,format=raw,if=none,id=os,readonly=on')
    args[drive] = 'file=' + name + '.fat,format=raw,if=none,id=os,readonly=on'
    args += ['-smbios', 'type=1,product=UnsplitTpmLab',
             '-chardev', 'socket,id=tpmsock,path=tpm.sock', '-tpmdev', 'emulator,id=tp,chardev=tpmsock',
             '-device', 'tpm-tis,tpmdev=tp', '-drive', 'file=token.raw,if=none,id=token,format=raw'
             + ('' if name == 'enroll' else ',readonly=on'), '-device', 'nvme,drive=token,serial=UOS-TOKEN']
    sock = work / 'tpm.sock'
    with subprocess.Popen(['swtpm', 'socket', '--tpm2', '--tpmstate', 'dir=vtpm', '--ctrl',
                           'type=unixio,path=tpm.sock', '--terminate'], cwd=work) as tpm:
        try:
            for _ in range(100):
                if sock.is_socket():
                    break
                time.sleep(.05)
            if tpm.poll() is not None or not sock.is_socket():
                raise RuntimeError('Virtual TPM unavailable')
            result = subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=60, check=True)
        finally:
            if tpm.poll() is None:
                tpm.terminate()
            tpm.wait(timeout=5)
            sock.unlink(missing_ok=True)
            (work / 'control').unlink(missing_ok=True)
    verify_result(name, result.stdout.decode(errors='replace'))
    print('PASS', name, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path, help='Trusted disposable Debian native conversion')
    p.add_argument('digest', help='Independent digest returned by convert_native')
    p.add_argument('shim', type=Path, help='Microsoft-signed distribution shim')
    p.add_argument('module', type=Path, nargs='?', help='Supply efivarfs.ko for the EFI runtime comparison')
    p.add_argument('--libraries', type=Path, default=Path('/usr/lib/x86_64-linux-gnu'))
    args = p.parse_args()
    if os.geteuid() == 0:
        raise PermissionError('Run as an ordinary user')
    preflight()
    source = args.source.resolve()
    release, _ = check_conversion(source, args.digest)
    if not args.shim.is_file() or (args.module is not None and not args.module.is_file()):
        raise ValueError('Use regular files for shim and efivarfs')
    with tempfile.TemporaryDirectory(prefix='unsplit-tpm-') as tmp:
        work = Path(tmp).resolve()
        prepare(work, source, release, args.shim.resolve(), args.module, args.libraries)
        for name in ('enroll', 'other', 'upgrade'):
            run(work, name)


if __name__ == '__main__':
    main()
