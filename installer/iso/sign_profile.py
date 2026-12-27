"""Sign a reviewed native conversion for exactly one Windows disk and ESP.

Run on a trusted, unprivileged Linux builder after independent review. The
approval digest covers request -> manifest -> kernel, ramdisk and root hash.
No Windows credential, owner private key or system.raw goes into the profile.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile
import uuid

from boot_profile import write_profile
from owner_lab import MANAGER
from mint_bitlocker import recovery_volume
from protected_boot import binding, unsigned_image
from protected_lab import SHIM, pin, sign, signed_menu, menu_source


def inputs(source, work, expected, external, recovery_protector_id=None):
    pin(source/'request', work/'pair', expected, 256)
    tag, host, esp, kind, digest, end = (work/'pair').read_bytes().decode('ascii').split('\n')
    if recovery_protector_id is not None and external is not None:
        raise ValueError('Select a single approved protector')
    kinds = ((recovery_volume(recovery_protector_id),) if recovery_protector_id is not None else
             ('tpm',) if external else ('plain', 'menu'))
    if (tag != 'Native-Switch-1' or end or str(uuid.UUID(host)) != host or str(uuid.UUID(esp)) != esp
            or esp == host or kind not in kinds or external == '0000-0000'):
        raise ValueError('The reviewed request and storage mode must match')
    pin(source/'manifest', work/'manifest', digest, 1024)
    fields = (work/'manifest').read_bytes().decode('ascii').split('\n')
    if (len(fields) != 10 or fields[0] != 'unsplit-native-1' or fields[-1]
            or str(uuid.UUID(fields[1])) != fields[1] or not re.fullmatch('[0-9][A-Za-z0-9._+-]{2,95}',fields[2])
            or not re.fullmatch('[1-9][0-9]{1,2}',fields[4]) or not 16 <= int(fields[4]) <= 128
            or not all(re.fullmatch('[0-9a-f]{64}',h) for h in fields[5:9])):
        raise ValueError('Invalid native manifest')
    binding(host, fields[1], external)
    menu_source(esp, fields[1], fields[3])
    pin(source/'kernel', work/'kernel', fields[6], 63 << 20)
    pin(source/'ramdisk', work/'ramdisk', fields[7], 128 << 20)
    return fields, host, esp, digest[:32] if kind=='menu' else None


def build(source, expected, shim, manager, output, external=None, recovery_protector_id=None):
    if (os.geteuid() == 0 or not re.fullmatch('[0-9a-f]{64}',expected)
            or output.exists() or output.is_symlink() or output.suffix != '.usboot'):
        raise ValueError('Use a regular builder account, a reviewed request digest and a new .usboot file')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        fields, host, esp, menu = inputs(source, work, expected, external, recovery_protector_id)
        measured = external or recovery_protector_id
        pin(shim, work/'shim.efi', SHIM, 4 << 20)
        pin(manager, work/'manager.efi', MANAGER, 4 << 20)
        with tempfile.TemporaryDirectory(dir='/dev/shm') as private:
            key, cert = Path(private)/'key', Path(private)/'cert'
            policy = None
            if measured:
                policy = Path(private)/'policy'
                sp.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072',
                        '-out',policy.with_suffix('.key')],check=True,stderr=sp.DEVNULL)
                sp.run(['openssl','pkey','-in',policy.with_suffix('.key'),'-pubout',
                        '-out',policy.with_suffix('.pem')],check=True)
            unsigned_image(work, work/'unsigned.efi', host, external, policy=policy,
                           esp=esp if measured else None, proof_esp=esp, recurring=menu,
                           recovery_protector_id=recovery_protector_id)
            sp.run(['openssl','req','-x509','-nodes','-newkey','rsa:3072','-sha256','-days','3650',
                    '-subj','/CN=Unsplit '+uuid.UUID(fields[1]).hex+'/',
                    '-addext','basicConstraints=critical,CA:FALSE','-addext','keyUsage=critical,digitalSignature',
                    '-keyout',key,'-out',cert], check=True, stderr=sp.DEVNULL)
            sp.run(['openssl','x509','-in',cert,'-outform','DER','-out',work/'owner.der'],check=True)
            sign(work,(key,cert),'unsigned.efi','direct.efi')
            if menu:
                from mint_menu import sign_menu
                with (work/'direct.efi').open('rb') as f:
                    slot=hashlib.file_digest(f,'sha256').hexdigest()[:32]
                sign_menu(work,esp,menu,slot,(key,cert),fields[3])
            else:
                signed_menu(work,fields,esp,(key,cert))
        public = ('pair','manifest','owner.der','manager.efi','shim.efi','menu.efi','direct.efi')
        digest = write_profile(output,{name:work/name for name in public})
        print('Owner certificate SHA-256', hashlib.sha256((work/'owner.der').read_bytes()).hexdigest())
        print('Verified profile SHA-256',digest)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path,help='Protected copy of request, manifest, kernel and ramdisk')
    cli.add_argument('expected',help='SHA-256 of the independently reviewed request')
    cli.add_argument('shim',type=Path)
    cli.add_argument('manager',type=Path)
    cli.add_argument('output',type=Path)
    cli.add_argument('--external',help='Experimental TPM pairing with the FAT volume ID of existing startup media')
    cli.add_argument('--recovery-protector-id',help='Only the public protector GUID for a reviewed recovery pairing')
    build(**vars(cli.parse_args()))
