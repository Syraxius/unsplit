"""Measured unlock for one request-bound Mint build. No volume keys in the kit."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile
import uuid

from build_guest import binary
from mint_modules import KERNEL
from protected_boot import binding, measured_tools
from protected_lab import pin

HERE = Path(__file__).resolve().parent
DIAG = HERE.parents[1]/'diagnostic'
# Ubuntu noble-updates linux-modules-7.0.0-44-generic 7.0.0-44.44~24.04.1.
# Device mapper, XTS, FAT, the TPM and xHCI are built in for this kernel.
PACKAGE = '17c1f3a8d3f8e8b0a7fac53939fb90066e2f7a8cd576413e6264d99fa1152683'
MODULES = {
    'arch/x86/crypto/aesni-intel.ko': 'd6e744bce04a743d6062792b9f193dbe25bc862faaffdf57be0d64f5e253b095',
    'drivers/md/dm-crypt.ko': '58ee7946befae5246f3ee7c45395166b215432524946ba0ef7ae7ea2c41cb973',
    'drivers/md/dm-zero.ko': 'd18255619db50a5921949591f8cb4fe7a06aa4b6ab7ab6794b9ba4cd39f018b3',
}
LOAD = ''.join('/modules/'+Path(name).name+'\n' for name in MODULES)
SCRIPTS = {name: HERE/name for name in ('protected-host', 'protected-tpm', 'pcr-phase')}
SCRIPTS['mint-bitlocker'] = DIAG/'mint-bitlocker'
FILES = (*SCRIPTS, 'key-volume', 'bound-root', 'pcr-runtime', 'load-crypto',
         'bin/cryptsetup', 'bin/systemd-creds', 'bin/tpm2')
PROMPT = 'bin/recovery-prompt'


def recovery_volume(value):
    """Only a public protector GUID can enter the signed build."""
    ident = uuid.UUID(value)
    if not ident.int or str(ident) != value.lower():
        raise ValueError('Expected a nonempty protector GUID')
    return 'recovery-'+ident.hex


def uses_recovery(volume):
    return bool(volume and re.fullmatch(r'recovery-(?!0{32})[0-9a-f]{32}',volume))


def version(volume):
    if uses_recovery(volume):
        return 'Mint-Recovery-1:'+volume[9:]
    return 'Mint-BitLocker-1' if volume else 'Mint-2'


def prompt_binary():
    # Rebuild during inspection so an unrelated input reader cannot pass by name.
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)/'prompt'
        sp.run(['cc','-static','-std=c11','-Os','-Wall','-Wextra','-Werror',
                '-Wl,--build-id=none',HERE/'recovery-prompt.c','-o',dest],check=True)
        return dest.read_bytes()


def bind_credential(root,volume,build):
    recovery = uses_recovery(volume)
    fields = binding((root/'bound-part').read_text().strip(), build, None if recovery else volume)
    if recovery:
        fields['key-volume'] = volume
        with (root/PROMPT).open('xb') as output:
            output.write(prompt_binary())
        (root/PROMPT).chmod(0o755)
    for name in ('bound-root','key-volume'):
        (root/name).write_text(fields[name]+'\n', 'ascii')


def check_options(session, volume, package):
    if volume is None and package is None:
        return False
    if (not session or package is None or not volume or
            not (uses_recovery(volume) or re.fullmatch('[a-fA-F0-9]{4}-[a-fA-F0-9]{4}', volume)) or
            volume == '0000-0000'):
        raise ValueError('BitLocker needs a persistent session, startup media or a recovery ID, and pinned modules')
    return True


def require_plain(root):
    if any((root/name).exists() or (root/name).is_symlink() for name in (*FILES, PROMPT)):
        raise ValueError('Unexpected protected components in a plain Mint image')


def reclaimed():
    # Keep the original paired base image and every plain profile NTFS-only.
    script = (DIAG/'reclaimed-init').read_bytes()
    test = b'[ "$(field "$win" TYPE)" = ntfs ]'
    if script.count(test) != 1:
        raise ValueError('Unknown Windows filesystem check')
    return script.replace(test, test.replace(b'ntfs', b'bitlocker'))


def validate(root, build, volume):
    if not re.fullmatch('[0-9a-f]{32}', build) or not uuid.UUID(build).int:
        raise ValueError('Invalid encrypted Mint build')
    check_options(True, volume, PACKAGE)
    expected = {name: path.read_bytes() for name, path in SCRIPTS.items()}
    if uses_recovery(volume):
        expected[PROMPT] = prompt_binary()
    elif (root/PROMPT).exists() or (root/PROMPT).is_symlink():
        raise ValueError('Unexpected local prompt in USB profile')
    expected.update({'bound-root': (build+'\n').encode(), 'mint-build': (build+'\n').encode(),
                     'key-volume': (volume.lower()+'\n').encode(), 'reclaimed': reclaimed(),
                     'pcr-runtime': b'', 'load-crypto': LOAD.encode()})
    for name in (*expected, *FILES):
        path = root/name
        if (path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or
                (name in expected and path.read_bytes() != expected[name]) or
                (name.startswith('bin/') and (not path.stat().st_size or not path.stat().st_mode & 0o111))):
            raise ValueError('Invalid protected Mint component '+name)
    for name, sha in MODULES.items():
        path = root/'modules'/Path(name).name
        if (path.is_symlink() or not path.is_file() or
                hashlib.sha256(path.read_bytes()).hexdigest() != sha):
            raise ValueError('Unexpected storage driver '+name)


def install(root, package, volume, build, release):
    if (release != KERNEL or not (root/'session-nvidia').is_file() or
            not check_options(True, volume, package)):
        raise ValueError('Unsupported encrypted Mint profile')
    require_plain(root)
    if uuid.UUID(build) == uuid.UUID((root/'bound-esp').read_text().strip()):
        raise ValueError('Duplicate slot identity')
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        work = Path(tmp)
        pin(package, work/'storage.deb', PACKAGE, 192 << 20)
        sp.run(['dpkg-deb','-x','storage.deb','unpacked'], cwd=work, check=True)
        for name in MODULES:
            src = work/'unpacked/lib/modules'/release/'kernel'/(name+'.zst')
            with (root/'modules'/Path(name).name).open('xb') as dst:
                sp.run(['zstd','-qdc',src], stdout=dst, check=True)
    (root/'reclaimed').write_bytes(reclaimed())
    (root/'load-crypto').write_text(LOAD, 'ascii')
    bind_credential(root,volume,build)
    measured_tools(root)
    binary(root, 'cryptsetup', shutil.which('cryptsetup'))
    (root/'pcr-runtime').touch(exist_ok=False)
    for name, src in SCRIPTS.items():
        shutil.copyfile(src, root/name)
        sp.run(['sh', '-n', root/name], check=True)
    validate(root, build, volume)


@contextmanager
def policy():
    # One signing identity for PCR 11 per build. Never reuse the owner's
    # Secure Boot key or allow policy material to enter the initramfs.
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        public, private = Path(tmp)/'policy.pem', Path(tmp)/'policy.key'
        sp.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072',
                '-out',private], stderr=sp.DEVNULL, check=True)
        sp.run(['openssl','pkey','-in',private,'-pubout','-out',public], check=True)
        yield ['--pcr-private-key',private,'--pcr-public-key',public,
               '--pcr-banks=sha256','--phases=enter-initrd']
