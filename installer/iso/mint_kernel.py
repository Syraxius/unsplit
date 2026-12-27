"""Offline kernel update inputs for the trusted Mint builder. No downloads."""
import hashlib
from pathlib import Path
import re
import subprocess as sp

from protected_lab import pin


def release_name(value):
    if not re.fullmatch(r'[0-9]{1,2}\.[0-9]{1,3}\.[0-9]{1,3}-[0-9]{1,5}-generic', value):
        raise ValueError('Expected a paired Ubuntu generic kernel release')
    return value


def kernel_list(data):
    """Check names before resolving paths. Module order is the load order."""
    head, *rows = data.splitlines()
    release = release_name(head)
    pins = {}
    for row in rows:
        match = re.fullmatch(r'([0-9a-f]{64})  (kernel|mint\.img|modules/[a-z0-9_-]{1,60}\.ko)',row)
        if not match or match[2] in pins:
            raise ValueError('Invalid or duplicate kernel manifest entry')
        pins[match[2]] = match[1]
    if not {'kernel','mint.img','modules/nvme.ko','modules/ntfs3.ko'} <= pins.keys() or len(pins)>64:
        raise ValueError('Incomplete or oversized kernel set')
    return release, pins


def update(work, root, source, expected, original):
    """The caller authenticates all inputs independently before extraction."""
    from diagnostic.mint_start import install
    if source.is_symlink() or (source/'modules').is_symlink():
        raise ValueError('Unexpected link in trusted kernel set')
    pin(source/'KERNEL',work/'KERNEL',expected,16384)
    release, pins = kernel_list((work/'KERNEL').read_text('ascii'))
    modules = root/'modules'
    if modules.is_symlink() or not modules.is_dir():
        raise ValueError('Unexpected module directory')
    modules.rename(work/'original-modules')
    modules.mkdir()
    load = []
    for name, sha in pins.items():
        if name in ('kernel','mint.img'):
            pin(source/name,work/('linux' if name=='kernel' else name),sha,
                (64 if name=='kernel' else 384)<<20)
            continue
        target = root/name
        pin(source/name,target,sha,16<<20)
        version = sp.check_output(['modinfo','-F','vermagic',target],text=True).split()
        if not version or version[0]!=release:
            raise ValueError('Module does not match the kernel')
        load.append('/'+name+'\n')
    (root/'load').write_text(''.join(load))
    (root/'kernel.sha256').write_text(pins['kernel']+'\n')
    profile = root/'profile'
    text = profile.read_text()
    if not text.startswith('release='+original+'\n'):
        raise ValueError('Unrecognized base profile')
    profile.write_text('release='+release+'\n'+text.split('\n',1)[1])
    install(root,work/'mint.img')
    return release


def check_certificate(der, driver):
    """Accept only a dedicated, self-signed RSA end entity for boot signing."""
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import Encoding
    if not 256 <= len(der) <= 3072:
        raise ValueError('Unexpected owner certificate size')
    owner = x509.load_der_x509_certificate(der)
    module = x509.load_der_x509_certificate(driver)
    key = owner.public_key()
    if (owner.public_bytes(Encoding.DER)!=der or not isinstance(key,rsa.RSAPublicKey)
            or key.key_size < 3072 or owner.issuer != owner.subject
            or owner.signature_hash_algorithm.name not in ('sha256','sha384','sha512')
            or module.public_key().public_numbers()==key.public_numbers()):
        raise ValueError('Use a separate RSA owner certificate for boot')
    owner.verify_directly_issued_by(owner)
    try:
        basic = owner.extensions.get_extension_for_class(x509.BasicConstraints)
        usage = owner.extensions.get_extension_for_class(x509.KeyUsage)
    except x509.ExtensionNotFound as exc:
        raise ValueError('Missing owner constraints') from exc
    if (not basic.critical or basic.value.ca or not usage.critical or
            usage.value!=x509.KeyUsage(True,False,False,False,False,False,False,False,False)):
        raise ValueError('Expected a non-CA, signature-only owner certificate')
    try:
        eku = owner.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return
    if list(eku)!=[x509.oid.ExtendedKeyUsageOID.CODE_SIGNING]:
        raise ValueError('Expected boot signing, separate from module signing')


def check_identity(key, cert, expected, driver):
    """Require an explicitly pinned public identity for repeat offline signing."""
    if (key.is_symlink() or not key.is_file() or key.stat().st_mode & 0o077 or
            cert.is_symlink() or not cert.is_file() or cert.stat().st_size > 8192):
        raise ValueError('Use a private key file and a pinned public certificate')
    # Only public certificate bytes are read by this process. sbsign reads the
    # protected key directly. sbverify checks every signature before publication.
    der = sp.check_output(['openssl','x509','-in',cert,'-outform','DER'])
    if hashlib.sha256(der).hexdigest()!=expected:
        raise ValueError('Unexpected offline signing certificate')
    check_certificate(der,driver)
    sp.run(['openssl','verify','-check_ss_sig','-trusted',cert,cert],check=True,stdout=sp.DEVNULL)
    sp.run(['openssl','x509','-in',cert,'-checkend','0','-noout'],check=True)
    return der
