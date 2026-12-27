"""Build a side-by-side Secure Boot candidate for a trusted, reclaimed Mint pair.

The caller independently verifies the private source UKI before using its digest.
No EFI system partition is mounted and no key is enrolled. Use the default
one-build key or an independently managed offline key for versioned updates.
"""
import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile
import uuid

from owner_lab import MANAGER
import mint_kernel
import mint_modules
import mint_bitlocker
from protected_lab import SHIM, pin, sign, signed_menu

ROOT = Path(__file__).resolve().parents[2]
DIAG = ROOT/'diagnostic'
LEGACY_START = '3e10bd7c12e0d754be904946c6d6c8644d061448897a9fdb8c4ded183469088c'
HANDOFF = '27f927150c1822ca38c9ab44c8a94e51355bc2c5fd2503e27117b70166f16c21'
sys.path.insert(0, str(ROOT))
from diagnostic.build import KERNEL_SHA, RELEASE


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def profile(root, release=RELEASE):
    """The signed profile is shell input. Accept only the paired-v2 grammar."""
    text = (root/'profile').read_text('ascii')
    sha = r'[a-f0-9]{64}'
    shape = (rf'release={re.escape(release)}\npair={sha}\nlayout={sha}\ntoken={sha}\n'
             rf'lab=0\nreuse_only=1\nimage_uuid_hash=({sha})\nnew_uuid=([0-9a-f-]{{36}})\n'
             rf'final_layout={sha}\n')
    match = re.fullmatch(shape, text)
    if not match:
        raise ValueError('Expected the paired Mint profile after reclamation')
    expected, image = match.groups()
    if (not uuid.UUID(image).int or str(uuid.UUID(image)) != image or
            hashlib.sha256((image+'\n').encode()).hexdigest() != expected):
        raise ValueError('Linux identity differs from the paired image')
    return image


def cmdline(original):
    words = original.split()
    required = ('ro', 'noresume', 'rdinit=/init', 'efi=noruntime', 'fstab=no',
                'systemd.gpt_auto=no', 'systemd.swap=no', 'console=tty0',
                'systemd.mask=systemd-hibernate.service', 'systemd.mask=udisks2.service')
    masks = ('sleep.target', 'hibernate.target', 'suspend.target', 'hybrid-sleep.target',
             'suspend-then-hibernate.target', 'fstrim.timer', 'casper-md5check.service',
             'apt-daily-upgrade.timer', 'apt-daily-upgrade.service', 'fwupd.service')
    required += tuple('systemd.mask='+name for name in masks)
    allowed = (*required, 'quiet', 'splash', 'loglevel=3', 'panic=0', 'unsplit.trial=09')
    if (not set(required).issubset(words) or len(words) != len(set(words)) or
            not set(words).issubset(allowed)):
        raise ValueError('Unexpected Mint kernel arguments')
    # The Ubuntu kernel needs EFI runtime services to import the owner's
    # enrolled driver key. The signed init mounts the variable store read-only.
    words.remove('efi=noruntime')
    # Let the installed distro start its own Plymouth theme after switch_root.
    if 'splash' not in words:
        words.append('splash')
    return ' '.join(words+['module.sig_enforce=1'])


def driver_id(path):
    """Extract the Ubuntu module-only signing key identifier for early diagnostics."""
    def extension(name):
        return sp.check_output(['openssl','x509','-inform','DER','-in',path,
                                '-noout','-ext',name], text=True).splitlines()[-1].strip()
    if extension('extendedKeyUsage') != 'Code Signing, 1.3.6.1.4.1.2312.16.1.2':
        raise ValueError('Expected an Ubuntu module-only public certificate')
    key = extension('subjectKeyIdentifier').replace(':','').lower()
    if not re.fullmatch('[0-9a-f]{40}',key):
        raise ValueError('Expected the paired module key identifier')
    return key


def transfer_script(preview):
    source = (DIAG/'mint-transfer').read_text()
    if not preview:
        return source
    # The normal writer must hold when storage is unclosed. In the
    # read-only preview even an incomplete mount move can safely reboot.
    recovery = '''hold_mint() {
    trap - EXIT
    echo "Mint preview could not start. The disk remained read-only."
    echo "Restarting in 15 seconds. Choose Windows Boot Manager."
    /preview/busybox sleep 15
    /preview/busybox reboot -f
    echo "If restart fails, power off and choose Windows Boot Manager."
    while :; do /preview/busybox sleep 60; done
}

'''
    source = recovery + source[source.index('transfer_mint() {'):]
    for old,new in [
        (' /root/run/initramfs/outer ntfs3 rw,', ' /root/run/initramfs/outer ntfs3 ro,'),
        ('[ -x /root/run/initramfs/shutdown ]',
         'grep -q " /root/run/initramfs/lower ext4 ro," /proc/mounts && '
         '[ ! -e /root/run/initramfs/shutdown ]'),
    ]:
        if source.count(old)!=1:
            raise ValueError('Unknown Mint preview transfer')
        source=source.replace(old,new)
    return source


def secure_handoff(path, preview=False):
    if digest(path) != HANDOFF:
        raise ValueError('Unknown initramfs-tools handoff')
    script = path.read_text()
    functions = '. /scripts/functions\n'
    script = script.replace(functions, functions+transfer_script(preview)+
                            '\ntrap hold_mint EXIT\npanic() { hold_mint; }\n')
    before = script[:script.index('# Move /run to the root')]
    cleanup = script[script.index("# don't leak"):script.index('# Move virtual filesystems')]
    execute = script[script.index('exec run-init '):].splitlines()[0]
    path.write_text(before+'transfer_mint || hold_mint\n'+cleanup+
                    'finish_mint || hold_mint\n'+execute+'\nhold_mint\n')
    if preview:
        script = path.read_text()
        changes = [
            ('grep -q "^$ROOT $rootmnt ext4 rw," /proc/mounts',
             'grep -q "^overlay $rootmnt overlay rw," /proc/mounts && '
             'grep -q "^$ROOT /run/initramfs/lower ext4 ro," /proc/mounts'),
        ]
        for old,new in changes:
            if script.count(old)!=1:
                raise ValueError('Unknown Mint preview handoff')
            script=script.replace(old,new)
        path.write_text(script)
    sp.run(['sh','-n',path],check=True)


def preview_profile(root, incident, modules=None):
    """Replace the writer at build time. No kernel flag can enable writes."""
    if incident!='none' and not re.fullmatch(r'stop09-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\.txt',incident):
        raise ValueError('Use only the exact reviewed busy-mount report name or none')
    if digest(root/'secure-mint')!=digest(DIAG/'mint-secure'):
        raise ValueError('Missing preview lockdown checks')
    if modules is not None:
        mint_modules.install(root,modules,RELEASE)
    for name in ('secure-mint','init','shutdown','capacity','check.pyz','bin/resize2fs',
                 'mint-build','unsplit-check.timer','unsplit-check.service'):
        (root/name).unlink(missing_ok=True)
    (root/'preview-incident').write_text(incident+'\n')
    for file,script in mint_modules.scripts(DIAG,modules is not None).items():
        with (root/file).open('xb') as target:
            target.write(script)
        sp.run(['sh','-n',root/file],check=True)
    (root/'init').chmod(0o755)
    mint_modules.validate(root,RELEASE,DIAG,digest)


def payload(work, esp, windows, kernel_set=None, kernel_digest=None, build_id=None,
            preview_incident=None, preview_modules=None, session_modules=None,
            startup_volume=None, storage_modules=None, menu_seed=None):
    sections = ('linux', 'initrd', 'uname', 'cmdline')
    sp.run(['objcopy', *['--dump-section=.'+s+'='+s for s in sections],
            'base.efi', 'parse.efi'], cwd=work, check=True)
    if digest(work/'linux') != KERNEL_SHA or (work/'uname').read_text() != RELEASE:
        raise ValueError('This builder requires the pinned Ubuntu kernel')
    args = cmdline((work/'cmdline').read_text('ascii'))
    root = work/'root'
    root.mkdir()
    sp.run(['bash', '-eo', 'pipefail', '-c',
            'zstd -qdc ../initrd | cpio -idm --quiet --no-absolute-filenames'],
           cwd=root, check=True)
    for name in ('profile','mint-profile','mint-handoff','kernel.sha256','load','mint-start','reclaimed'):
        path = root/name
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError('Missing or invalid paired file '+name)
    if ((root/'kernel.sha256').read_text().strip() != KERNEL_SHA or
            digest(root/'reclaimed') != digest(DIAG/'reclaimed-init') or
            digest(root/'mint-start') not in (LEGACY_START, digest(DIAG/'mint-start'))):
        raise ValueError('Unrecognized Mint startup components')
    image = profile(root)
    mint_bitlocker.require_plain(root)
    release = RELEASE
    if kernel_set is not None:
        release = mint_kernel.update(work,root,kernel_set,kernel_digest,RELEASE)
    secure_handoff(root/'mint-handoff',preview_incident is not None)
    if len({image, esp, windows}) != 3:
        raise ValueError('Partition and Linux IDs must differ')
    for line in (root/'load').read_text('ascii').splitlines():
        if not re.fullmatch(r'/modules/[a-z0-9_-]+\.ko', line) or not (
                root/line[1:]).read_bytes().endswith(b'~Module signature appended~\n'):
            raise ValueError('Expected signed, paired kernel modules')
    shutil.rmtree(root/'verify')
    for name in ('migrate', 'bin/rsync'):
        (root/name).unlink(missing_ok=True)
    for src, dst in [('internal-init','init'), ('internal-shutdown','shutdown'), ('mint-start','mint-start'),
                     ('capacity-init','capacity'), ('mint-secure','secure-mint')]:
        target = root/dst
        target.unlink(missing_ok=True)
        shutil.copyfile(DIAG/src, target)
        target.chmod(0o755 if dst in ('init','shutdown') else 0o644)
        sp.run(['sh','-n',target],check=True)
    sp.run(['cc','-static','-Os','-s','-Wall','-Wextra','-Werror', DIAG/'trial-clock.c',
            '-o',root/'bin/trial-clock'],check=True)
    (root/'bound-driver').write_text(driver_id(work/'driver.der')+'\n')
    (root/'bound-esp').write_text(esp+'\n')
    (root/'bound-part').write_text(windows+'\n')
    if build_id:
        (root/'mint-build').write_text(build_id+'\n')
    if preview_incident is not None:
        preview_profile(root,preview_incident,preview_modules)
        args += ' systemd.mask=NetworkManager.service systemd.mask=systemd-networkd.service'
    elif session_modules is not None:
        mint_modules.install(root,session_modules,release)
        (work/'drivers').mkdir()
        for name in mint_modules.MODULES:
            (root/'canonical'/name).rename(work/'drivers'/name)
        for name,contents in mint_modules.scripts(DIAG,True,session=True).items():
            path = root/name
            path.unlink(missing_ok=True)
            with path.open('xb') as stream:
                stream.write(contents)
            path.chmod(0o755 if name in ('init','shutdown') else 0o644)
            sp.run(['sh','-n',path],check=True)
        mint_modules.validate(root,release,DIAG,digest,session=True)
    protected = mint_bitlocker.check_options(session_modules is not None, startup_volume, storage_modules)
    if menu_seed is not None:
        import mint_menu
        mint_menu.install(root,menu_seed,image,release,DIAG)
    if protected:
        mint_bitlocker.install(root, storage_modules, startup_volume, build_id, release)
    sp.run(['bash','-eo','pipefail','-c',
            'find . -print0 | LC_ALL=C sort -z | cpio -0 --quiet --owner=0:0 -o -H newc | zstd -q -5 >../secured'],
           cwd=root, check=True)
    with (mint_bitlocker.policy() if protected else nullcontext([])) as policy:
        sp.run(['ukify','build','--config=/dev/null','--no-sign-kernel',
                '--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub','--linux','linux',
                '--initrd','secured','--uname',release,'--cmdline',args,
                '--os-release=ID=linuxmint\nPRETTY_NAME="Linux Mint 22.3 Zena"',
                *policy,'--output','unsigned.efi'],cwd=work,check=True)
    return image, release


@contextmanager
def signing_identity():
    # A separate, non-CA key for precisely one menu and one UKI.
    with tempfile.TemporaryDirectory(dir='/dev/shm') as folder:
        key, cert = Path(folder)/'key', Path(folder)/'cert'
        sp.run(['openssl','req','-x509','-nodes','-newkey','rsa:3072','-sha256',
                '-days','365','-subj','/CN=Unsplit Mint '+uuid.uuid4().hex+'/',
                '-addext','basicConstraints=critical,CA:FALSE','-addext','keyUsage=critical,digitalSignature',
                '-keyout',key,'-out',cert],check=True,stderr=sp.DEVNULL)
        yield key, cert


def build(base, expected, esp, windows, shim, manager, driver, driver_digest, output, *,
          kernel_set=None, kernel_digest=None, signing_key=None, signing_cert=None,
          owner_digest=None, preview_incident=None, preview_modules=None, session_modules=None,
          startup_volume=None, storage_modules=None, menu_seed=None):
    esp, windows = str(uuid.UUID(esp)), str(uuid.UUID(windows))
    if (os.geteuid() == 0 or not uuid.UUID(esp).int or not uuid.UUID(windows).int or
            not re.fullmatch('[a-f0-9]{64}',expected)):
        raise ValueError('Use an unprivileged builder and independently checked IDs and digest')
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    repeat = any(item is not None for item in (signing_key, signing_cert, owner_digest))
    preview=preview_incident is not None
    session=session_modules is not None
    protected = mint_bitlocker.check_options(session, startup_volume, storage_modules)
    if menu_seed is not None and (not session or protected or preview or repeat or kernel_set is not None):
        raise ValueError('The permanent menu requires a dedicated plain, signed Mint session')
    if session and (preview or kernel_set is not None or repeat):
        raise ValueError('Persistent Canonical boot requires a separate signing identity and the paired kernel')
    if preview_modules is not None and not preview:
        raise ValueError('Canonical NVIDIA substitution requires the read-only preview')
    if preview and (repeat or kernel_set is not None):
        raise ValueError('A preview always uses a dedicated disposable key and the pinned Mint kernel')
    if repeat and not all((signing_key, signing_cert, owner_digest)):
        raise ValueError('Supply the offline key, certificate and trusted DER fingerprint together')
    if (kernel_set is None) != (kernel_digest is None) or (kernel_set and not repeat):
        raise ValueError('Kernel updates need pinned inputs and an offline owner identity')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        pin(base,work/'base.efi',expected,100<<20)
        pin(shim,work/'shim.efi',SHIM,4<<20)
        pin(manager,work/'manager.efi',MANAGER,4<<20)
        pin(driver,work/'driver.der',driver_digest,16<<10)
        build_id = uuid.uuid4().hex if repeat or session else None
        image, release = payload(work,esp,windows,kernel_set,kernel_digest,build_id,
                                 preview_incident,preview_modules,session_modules,startup_volume,storage_modules,menu_seed)
        if repeat:
            der = mint_kernel.check_identity(signing_key, signing_cert, owner_digest,
                                             (work/'driver.der').read_bytes())
            (work/'pinned.der').write_bytes(der)
            sp.run(['openssl','x509','-inform','DER','-in',work/'pinned.der',
                    '-out',work/'pinned.pem'],check=True)
            identity = nullcontext((signing_key.resolve(),work/'pinned.pem'))
        else:
            identity = signing_identity()
        with identity as signer:
            sp.run(['openssl','x509','-in',signer[1],'-outform','DER','-out',work/'owner.der'],check=True)
            sign(work,signer,'unsigned.efi','direct.efi')
            slot = digest(work/'direct.efi')[:32] if build_id or preview else uuid.UUID(image).hex
            label = 'Mint preview - temporary RAM session' if preview else 'Linux Mint 22.3 Zena'
            if mint_bitlocker.uses_recovery(startup_volume):
                label += ' (experimental encrypted boot)'
            # The initrd must know where to seal the key before the UKI is
            # signed. Keep the independent UKI hash check in both modes.
            directory = build_id if protected else slot
            if menu_seed is not None:
                import mint_menu
                mint_menu.sign_menu(work,esp,build_id,directory,signer)
            else:
                signed_menu(work,['',directory,release,label],esp,signer)
        label = 'Unsplit-'+directory
        bundle = work/'candidate'
        efi = bundle/'EFI'/label
        efi.mkdir(parents=True)
        for src, dst in [('direct.efi','linux.efi'),('menu.efi','grubx64.efi'),
                         ('shim.efi','shimx64.efi'),('manager.efi','mmx64.efi')]:
            shutil.copyfile(work/src,efi/dst)
        for name in ('owner.der','driver.der'):
            shutil.copyfile(work/name,bundle/name)
        if session:
            (work/'drivers').rename(bundle/'drivers')
        if build_id:
            token = (work/'root/profile').read_text().split('\ntoken=',1)[1].splitlines()[0]
            version = 'Mint-Menu-1' if menu_seed is not None else mint_bitlocker.version(startup_volume)
            (bundle/'pair').write_text('\n'.join((version,esp,windows,image,token,release,build_id,slot))+'\n')
        if preview:
            (bundle/'preview').write_text('\n'.join(('Preview-1',esp,windows,image,release,slot,preview_incident))+'\n')
        checks = ''.join(f'{digest(p)}  {p.relative_to(bundle)}\n'
                         for p in sorted(bundle.rglob('*')) if p.is_file())
        (bundle/'SHA256SUMS').write_text(checks)
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        bundle.rename(output)
        print('Mint candidate verified. Owner certificate SHA-256',digest(output/'owner.der'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    parser.add_argument('expected')
    parser.add_argument('esp')
    parser.add_argument('windows')
    parser.add_argument('shim',type=Path)
    parser.add_argument('manager',type=Path)
    parser.add_argument('driver',type=Path,help='public DER module certificate from Mint')
    parser.add_argument('driver_digest',help='independently verified SHA-256 of that certificate')
    parser.add_argument('output',type=Path)
    parser.add_argument('--kernel-set',type=Path)
    parser.add_argument('--kernel-digest',help='independent SHA-256 of trusted KERNEL manifest')
    parser.add_argument('--signing-key',type=Path)
    parser.add_argument('--signing-cert',type=Path)
    parser.add_argument('--owner-digest',help='independent SHA-256 of public owner certificate DER')
    parser.add_argument('--preview-incident',help='Build the read-only preview. Pass none or one reviewed report filename')
    parser.add_argument('--preview-modules',type=Path,help='Pinned Ubuntu NVIDIA Server Open package for RAM preview only')
    parser.add_argument('--session-modules',type=Path,help='Pinned Ubuntu package for a request-bound persistent Mint session')
    enrollment = parser.add_mutually_exclusive_group()
    enrollment.add_argument('--startup-volume',help='FAT volume ID of the enrollment USB (abcd-1234), never a key')
    enrollment.add_argument('--recovery-protector-id',dest='startup_volume',type=mint_bitlocker.recovery_volume,
                            help='Experimental encrypted boot. Use the public protector GUID only, never a recovery password.')
    parser.add_argument('--storage-modules',type=Path,help='Pinned Ubuntu linux-modules package for BitLocker')
    build(**vars(parser.parse_args()))
