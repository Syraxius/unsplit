"""Boot a trusted Unsplit test conversion through shim on disposable OVMF.

No host firmware access, host disks, persistent signing keys or Windows setup.
The only enrollment target is a private copy of the virtual firmware variables.
"""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time
import uuid

from native_lab import fixture, machine
from power_lab import digest, sample
from vm import GIB, OVMF, preflight


def check_conversion(source, expected):
    manifest = source / 'manifest'
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 1024:
        raise ValueError('Expected a regular native manifest')
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Use the independent digest from a trusted lab conversion')
    fields = data.decode('ascii').splitlines()
    if (len(fields) != 9 or fields[0] != 'unsplit-native-1' or
            str(uuid.UUID(fields[1])) != fields[1] or
            not re.fullmatch('[0-9][a-zA-Z0-9+._-]{2,95}', fields[2]) or
            not 16 <= int(fields[4]) <= 128):
        raise ValueError('Invalid test manifest')
    size = int(fields[4])
    for name, limit, sha in zip(('kernel', 'ramdisk', 'system.raw'),
                                (63 << 20, 128 << 20, size * GIB), fields[6:], strict=True):
        path = source / name
        if (path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit
                or (name == 'system.raw' and path.stat().st_size != limit)):
            raise ValueError('Invalid fixture ' + name)
        with path.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != sha:
                raise ValueError('Conversion changed since verification')
    return fields[2], size


def command_line(part, *, serial=True):
    # Use the live menu's exact policy for graphical boots. Only the serial
    # test console needs to suppress the splash and expose early boot messages.
    config = Path(__file__).with_name('native.cfg').read_text()
    line, = re.findall(r'if linux "\$2/kernel" (.+?); then', config)
    if not line.endswith('unsplit.part="$3" console=tty0') or 'efi=noruntime' not in line.split():
        raise ValueError('Review the native kernel arguments')
    line = line.replace('unsplit.part="$3"', 'unsplit.part=' + str(uuid.UUID(part)))
    if serial:
        line = ' '.join(word for word in line.split() if word not in ('quiet', 'splash'))
        line = line.replace('console=tty0', 'console=ttyS0')
    return line


@contextmanager
def disposable_signer(work, *, variables=None):
    # Only the test certificate goes into the private shim trust store. The
    # ephemeral key is destroyed before any test guest starts.
    template = OVMF / 'OVMF_VARS_4M.ms.fd'
    variables = template if variables is None else variables
    if (variables.is_symlink() or not variables.is_file() or
            variables.stat().st_size != template.stat().st_size):
        raise ValueError('Expected a private copy of the OVMF variables')
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        key, cert = Path(tmp) / 'key', Path(tmp) / 'cert'
        subprocess.run(['openssl', 'req', '-x509', '-nodes', '-newkey', 'rsa:3072',
                        '-sha256', '-days', '1', '-subj', '/CN=Unsplit disposable OVMF test/',
                        '-keyout', key, '-out', cert], check=True, stderr=subprocess.DEVNULL)
        subprocess.run(['virt-fw-vars', '-i', variables,
                        '--add-mok', str(uuid.uuid4()), cert, '-o', work / 'approved.fd'], check=True)
        yield key, cert


def signed_image(work, source, part, release):
    unsigned = work / 'unsigned.efi'
    subprocess.run(['ukify', 'build', '--config=/dev/null', '--no-sign-kernel',
                    '--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub',
                    '--linux', source / 'kernel', '--initrd', source / 'ramdisk',
                    '--cmdline', command_line(part), '--uname', release, '--os-release=ID=unsplit',
                    '--output', unsigned], check=True)
    with disposable_signer(work) as (key, cert):
        subprocess.run(['sbsign', '--key', key, '--cert', cert, '--output',
                        work / 'signed.efi', unsigned], check=True)
        subprocess.run(['sbverify', '--cert', cert, work / 'signed.efi'], check=True)


def prepare(work, source, shim, release, size):
    part = str(uuid.uuid4())
    with (work / 'disk.raw').open('xb') as disk:
        disk.truncate((size + 96) * GIB)
    subprocess.run(['sfdisk', '--no-reread', 'disk.raw'], cwd=work, check=True, text=True,
                   input=('label: gpt\nstart=2048,size=524288,type=U\n'
                          'type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid=' + part + '\n'),
                   stdout=subprocess.DEVNULL)
    signed_image(work, source, part, release)
    subprocess.run(['mkfs.vfat', '-C', 'esp.fat', '262144'], cwd=work, check=True)
    subprocess.run(['mmd', '-i', 'esp.fat', '::/EFI', '::/EFI/BOOT'], cwd=work, check=True)
    subprocess.run(['mcopy', '-i', 'esp.fat', shim, '::/EFI/BOOT/BOOTX64.EFI'], cwd=work, check=True)
    fixture(work, source, 'setup')
    return part


def secure_machine(readonly):
    args = machine()
    if readonly:
        args[args.index('file=disk.raw,format=raw,if=none,id=os')] += ',readonly=on'
    args[args.index('q35,accel=kvm')] += ',smm=on'
    args[args.index('-monitor')+1] = 'unix:control,server=on,wait=off'
    return args + ['-global', 'driver=cfi.pflash01,property=secure,value=on',
                   '-drive', f'if=pflash,format=raw,unit=0,file={OVMF}/OVMF_CODE_4M.secboot.fd,readonly=on',
                   '-drive', 'if=pflash,format=raw,unit=1,file=vars.fd']


def boot(work, name, approved, signed):
    # shim's default second-stage filename. This file is the UKI, not GRUB.
    image = 'signed.efi' if signed else 'unsigned.efi'
    subprocess.run(['mcopy', '-o', '-i', 'esp.fat', image, '::/EFI/BOOT/grubx64.efi'],
                   cwd=work, check=True)
    with (work / 'disk.raw').open('r+b') as disk, (work / 'esp.fat').open('rb') as fat:
        disk.seek(1048576)
        shutil.copyfileobj(fat, disk)
    shutil.copyfile(work / 'approved.fd' if approved else OVMF / 'OVMF_VARS_4M.ms.fd',
                    work / 'vars.fd')
    log = work / (name + '.log')
    accept = approved and signed
    args = secure_machine(readonly=not accept)
    with log.open('xb') as out, subprocess.Popen(args, cwd=work, stdin=subprocess.DEVNULL,
                                                stdout=out, stderr=out) as proc:
        try:
            deadline = time.monotonic() + (120 if accept else 30)
            while time.monotonic() < deadline:
                data = log.read_bytes()
                if (not accept and b'Verification failed: (0x1A) Security Violation' in data
                        and b'Linux version ' not in data):
                    print('PASS rejected', name, flush=True)
                    return
                if accept and b'login:' in data:
                    break
                if proc.poll() is not None or b'UNSPLIT-STOP' in data or b'STOP 09' in data:
                    raise RuntimeError('Unexpected boot outcome. See ' + str(log))
                time.sleep(.25)
            else:
                raise TimeoutError('No explicit boot result. See ' + str(log))
            if (b'Checking Linux storage' not in data or
                    b'secureboot: Secure boot enabled' not in data or
                    b'Kernel is locked down from EFI Secure Boot' not in data):
                raise RuntimeError('Missing Secure Boot or kernel lockdown evidence')
            with socket.socket(socket.AF_UNIX) as control:
                control.settimeout(5)
                control.connect(str(work / 'control'))
                control.recv(2048)
                control.sendall(b'sendkey ctrl-alt-delete\n')
                proc.wait(timeout=100)
            if proc.returncode or b'STOP 09' in log.read_bytes():
                raise RuntimeError('Shutdown failed. See ' + str(log))
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            (work / 'control').unlink(missing_ok=True)


def hibernation_check(work, part, name, data):
    # Copy only the approved ESP. The NTFS file is made from scratch and
    # exposed read-only. No boot or shutdown receipt should be written here.
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        root = Path(tmp)
        volume = sample(root, data)
        shutil.copyfile(work / 'approved.fd', root / 'vars.fd')
        disk = root / 'disk.raw'
        with disk.open('xb') as f:
            f.truncate(390 << 20)
        subprocess.run(['sfdisk', '--no-reread', disk], check=True, text=True,
                       input=('label: gpt\nstart=2048,size=524288,type=U\n'
                              'start=526336,size=262144,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid='
                              + part + '\n'), stdout=subprocess.DEVNULL)
        with disk.open('r+b') as f:
            f.seek(1048576)
            for path in (work / 'esp.fat', volume):
                with path.open('rb') as src:
                    shutil.copyfileobj(src, f)
        before = digest(disk)
        log = subprocess.run(secure_machine(readonly=True), cwd=root, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=60, check=True).stdout
        if (before != digest(disk) or b'secureboot: Secure boot enabled' not in log
                or b'Hibernation file present.' not in log or b'UNSPLIT-STOP windows' not in log
                or b'Checking Linux storage' in log):
            raise RuntimeError('Unexpected hibernation guard result for ' + name)
        print('PASS hibernation guard', name, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path, help='Trusted disposable native conversion')
    p.add_argument('digest', help='SHA-256 returned by convert_native')
    p.add_argument('shim', type=Path, help='Microsoft-signed x64 distribution shim')
    p.add_argument('results', type=Path, help='New private directory on a sparse-capable volume')
    args = p.parse_args()
    if os.geteuid() == 0:
        raise PermissionError('Run as an ordinary user')
    preflight()
    source, shim = args.source.resolve(), args.shim.resolve()
    release, size = check_conversion(source, args.digest)
    if not shim.is_file() or shutil.disk_usage(args.results.parent).free < (size + 8) * GIB:
        raise ValueError('Check shim and available scratch space')
    args.results.mkdir(mode=0o700)
    work = args.results.resolve()
    part = prepare(work, source, shim, release, size)
    boot(work, 'unapproved', False, True)
    boot(work, 'unsigned', True, False)
    boot(work, 'approved', True, True)
    fixture(work, source, 'secure-check')
    boot(work, 'without-enrollment', False, True)
    hibernation_check(work, part, 'hibr', b'hibr' + bytes(8188))
    hibernation_check(work, part, 'zero', bytes(8192))
    print('PASS Secure Boot, lockdown, login, shutdown, offline ext4 check and NTFS reserve')


if __name__ == '__main__':
    main()
