"""Canonical prebuilt modules for the paired Mint kernel."""
from pathlib import Path
import subprocess as sp
import tempfile

from protected_lab import pin

# Ubuntu noble-updates/restricted linux-modules-nvidia-595-server-open-7.0.0-44-generic
# 7.0.0-44.44~24.04.1+1 amd64. Recheck the signed archive index before updating.
KERNEL = '7.0.0-44-generic'
PACKAGE = 'f4b1ecac12a7d3d9c90e9743b4150f3d0d9adb07c0c12f2dc8cab6f4d3d4644f'
MODULES = {
    'nvidia-drm.ko': '1723d5b222ee7addc64f9df9e9b192f8d46c73f70b54198567a3ae4e5f15104c',
    'nvidia-modeset.ko': 'a324f0f7bea76f0907a9565dfe045dd1388057723630243dd473a521fe7a33c8',
    'nvidia-peermem.ko': 'f3e9a771e2cd54f61adf1a635236d5e807f28aab030f9f9ecb9f03f6337cc11e',
    'nvidia-uvm.ko': 'f31330efe63cad93d7b13d0a9aaf5cb086ab97069031bacebfc83af9febde041',
    'nvidia.ko': '5a28bfa4e91b09c906e733c5d8029fbd1e60f493d11bcc5e83bdad52154575c7',
}
MANIFEST = ''.join(f'{sha}  {name}\n' for name,sha in MODULES.items()).encode('ascii')


def install(root, package, release):
    if release != KERNEL:
        raise ValueError('Unsupported kernel for the Canonical preview')
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        work = Path(tmp)
        if package.is_dir() and not package.is_symlink():
            # A signed session already carries these exact five modules.
            source = package
        else:
            pin(package,work/'modules.deb',PACKAGE,16<<20)
            sp.run(['dpkg-deb','-x','modules.deb','unpacked'],cwd=work,check=True)
            source = work/'unpacked/lib/modules'/release/'kernel/nvidia-595srv-open'
        dest = root/'canonical'
        dest.mkdir()
        for name,sha in MODULES.items():
            pin(source/name,dest/name,sha,32<<20)
        (dest/'SHA256SUMS').write_bytes(MANIFEST)


def scripts(diag, canonical, *, session=False):
    """Only replace the DKMS readiness diagnostic for a pinned Canonical set."""
    preflight = (diag/'mint-secure').read_text('ascii').split('trap secure_stop EXIT\n')
    if len(preflight)!=2 or 'Kernel is locked down from EFI Secure Boot' not in preflight[1]:
        raise ValueError('Missing preview lockdown checks')
    init = (diag/'mint-preview').read_text('ascii')
    security = preflight[1]
    result = {}
    if canonical:
        marker = 'mkdir "$native/preview"\n'
        start = '# A readiness check for this paired DKMS driver.'
        end = '    stop "Mint did not load the NVIDIA signing key. Check MOK enrollment."\n'
        if init.count(marker)!=1 or security.count(start)!=1 or security.count(end)!=1:
            raise ValueError('Unknown Mint driver preflight')
        before,check = security.split(start)
        _,after = check.split(end)
        security = before + (
            'step "Checking Canonical NVIDIA drivers"\n'
            '(cd /canonical && /bin/sha256sum -c SHA256SUMS) || stop "Driver verification failed."\n'
        ) + after
        if session:
            # The owner-signed UKI pins each module. Read and check the
            # separate files only after the paired host is mounted read-only.
            security=security.replace(
                '(cd /canonical && /bin/sha256sum -c SHA256SUMS) || stop "Driver verification failed."',
                '[ -f /canonical/SHA256SUMS ] || stop "Missing signed driver manifest."')
            return {
                'init': (diag/'internal-init').read_bytes(),
                'shutdown': (diag/'internal-shutdown').read_bytes(),
                'secure-mint': (preflight[0]+'trap secure_stop EXIT\n'+security).encode('ascii'),
                'session-nvidia': (diag/'mint-session-nvidia').read_bytes(),
            }
        init = init.replace(marker,'. /preview-nvidia\n'+marker)
        result['preview-nvidia'] = (diag/'mint-preview-nvidia').read_bytes()
    result['init'] = init.encode('ascii')
    result['preview-security'] = security.encode('ascii')
    return result


def validate(root, release, diag, digest, *, session=False):
    dest = root/'canonical'
    canonical = dest.is_dir()
    if session:
        if not canonical or not (root/'mint-build').is_file() or any(
                (root/name).exists() or (root/name).is_symlink()
                for name in ('preview-incident','preview-security','preview-nvidia','migrate')):
            raise ValueError('Missing or conflicting persistent driver profile')
    elif (root/'session-nvidia').exists() or (root/'session-nvidia').is_symlink():
        raise ValueError('Persistent driver profile in a preview')
    if dest.is_symlink() or (dest.exists() and not canonical):
        raise ValueError('Unexpected preview driver directory')
    if canonical:
        files = {'SHA256SUMS'} if session else {*MODULES,'SHA256SUMS'}
        if (release != KERNEL or {p.name for p in dest.iterdir()} != files or
                any(p.is_symlink() or not p.is_file() for p in dest.iterdir()) or
                (dest/'SHA256SUMS').read_bytes()!=MANIFEST or
                (not session and any(digest(dest/name)!=sha for name,sha in MODULES.items()))):
            raise ValueError('Unexpected Canonical NVIDIA modules')
    elif (root/'preview-nvidia').exists() or (root/'preview-nvidia').is_symlink():
        raise ValueError('Missing Canonical NVIDIA modules')
    for name,expected in scripts(diag,canonical,session=session).items():
        path = root/name
        if path.is_symlink() or not path.is_file() or path.read_bytes()!=expected:
            raise ValueError('Invalid Mint startup component '+name)
