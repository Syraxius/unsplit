"""Verify independently approved Mint slots before packaging Windows recovery."""
import argparse
import os
from pathlib import Path
import re
import tempfile
import subprocess as sp
import uuid

import mint_kernel
import mint_modules
import mint_bitlocker
from mint_secure import digest, profile, driver_id
from owner_lab import INSTALLER, MANAGER, SOURCES
from protected_lab import pin, SHIM

FILES = {'shimx64.efi':'shim.efi','mmx64.efi':'manager.efi',
         'grubx64.efi':'menu.efi','linux.efi':'direct.efi'}


def pairing(text, *, protected=False, volume=None):
    version, esp, part, image, token, release, build, slot = text.splitlines()
    ids = (esp,part,image)
    expected = mint_bitlocker.version(volume or 'usb') if protected else 'Mint-2'
    if (version!=expected or (volume and not protected) or len(set(ids))!=3 or
            any(not uuid.UUID(x).int or str(uuid.UUID(x))!=x for x in ids) or
            not re.fullmatch('[0-9a-f]{32}',build) or not uuid.UUID(build).int or
            not re.fullmatch('[0-9a-f]{64}',token) or not re.fullmatch('[0-9a-f]{32}',slot)):
        raise ValueError('Invalid paired slot')
    return (*ids,token,mint_kernel.release_name(release),build,slot)


def inspect(work, kit, expected, *, legacy=False, preview=False, session=False, permanent=False):
    """Copy only known, hash-pinned files into a new private directory."""
    efi, = (kit/'EFI').iterdir()
    if (not re.fullmatch('Unsplit-[a-f0-9]{32}',efi.name) or efi.is_symlink() or
            (kit/'EFI').is_symlink() or kit.is_symlink()):
        raise ValueError('Unknown paired entry')
    files = {f'EFI/{efi.name}/{src}':dst for src,dst in FILES.items()}
    files.update({'driver.der':'driver.der','owner.der':'owner.der'})
    if sum((preview,legacy,session))>1:
        raise ValueError('Choose one boot profile')
    if session:
        if (kit/'drivers').is_symlink():
            raise ValueError('Unexpected driver directory link')
        files.update({'drivers/'+name:name for name in mint_modules.MODULES})
    if preview:
        files['preview']='preview'
    elif not legacy:
        files['pair']='pair'
    pin(kit/'SHA256SUMS',work/'sums',expected,4096)
    for row in (work/'sums').read_text('ascii').splitlines():
        value, name = row.split('  ')
        if name not in files:
            raise ValueError('Unexpected or duplicate paired file')
        pin(kit/name,work/files.pop(name),value,64<<20)
    if files or digest(work/'shim.efi')!=SHIM or digest(work/'manager.efi')!=MANAGER:
        raise ValueError('Incomplete or unapproved candidate')
    def run(*cmd):
        sp.run(cmd,cwd=work,check=True,stdout=sp.DEVNULL)
    run('openssl','x509','-inform','DER','-in','owner.der','-out','owner.pem')
    if not legacy:
        mint_kernel.check_certificate((work/'owner.der').read_bytes(),(work/'driver.der').read_bytes())
        run('openssl','verify','-check_ss_sig','-trusted','owner.pem','owner.pem')
    for binary in ('menu.efi','direct.efi'):
        run('sbverify','--cert','owner.pem',binary)
    run('objcopy','--dump-section=.initrd=initrd','--dump-section=.linux=kernel',
        '--dump-section=.uname=release','direct.efi','parse.efi')
    source = work/'source'
    source.mkdir()
    # Only authenticated output from the isolated Mint builder may be unpacked.
    run('bash','-eo','pipefail','-c',
        'cd source; zstd -qdc ../initrd | cpio --quiet --no-absolute-filenames -idm')
    release = mint_kernel.release_name((work/'release').read_text('ascii'))
    image = profile(source, release)
    if digest(work/'kernel') != (source/'kernel.sha256').read_text().strip():
        raise ValueError('Incorrect kernel binding')
    token = (source/'profile').read_text().split('\ntoken=',1)[1].splitlines()[0]
    slot = uuid.UUID(image).hex if legacy else digest(work/'direct.efi')[:32]
    protected = (source/'mint-bitlocker').exists()
    volume = None
    if protected:
        if not session:
            raise ValueError('BitLocker requires a signed persistent session')
        build = (source/'mint-build').read_text('ascii').strip()
        volume = (source/'key-volume').read_text('ascii').strip()
        mint_bitlocker.validate(source, build, volume)
        run('objcopy','--dump-section=.pcrsig=signature','--dump-section=.pcrpkey=public',
            'direct.efi','parse.efi')
        if not all((work/name).is_file() and (work/name).stat().st_size for name in ('signature','public')):
            raise ValueError('Missing measured boot policy')
    else:
        mint_bitlocker.require_plain(source)
    if efi.name != 'Unsplit-'+(build if protected else slot):
        raise ValueError('Wrong boot directory')
    info = ((source/'bound-esp').read_text().strip(),(source/'bound-part').read_text().strip(),
            image,token,release,None if legacy or preview else (source/'mint-build').read_text().strip(),slot)
    if preview:
        from mint_secure import DIAG
        mint_modules.validate(source,release,DIAG,digest)
        incident=(source/'preview-incident').read_text('ascii').strip()
        if ((work/'preview').read_text('ascii')!='\n'.join(('Preview-1',*info[:3],release,slot,incident))+'\n' or
                any((source/name).exists() for name in ('shutdown','capacity','mint-build','secure-mint'))):
            raise ValueError('Invalid preview binding or persistent startup components')
    elif permanent:
        if not session or protected or (work/'pair').read_text('ascii')!='\n'.join(('Mint-Menu-1',*info))+'\n':
            raise ValueError('Unexpected permanent menu binding')
    elif not legacy and pairing((work/'pair').read_text('ascii'),protected=protected,volume=volume)!=info:
        raise ValueError('Pairing metadata disagrees with signed image')
    if session:
        from mint_secure import DIAG, KERNEL_SHA
        if digest(work/'kernel')!=KERNEL_SHA or any(
                digest(work/name)!=sha for name,sha in mint_modules.MODULES.items()):
            raise ValueError('Wrong signed session kernel or drivers')
        if permanent:
            import mint_menu
            mint_menu.validate(source,image,release,DIAG)
        else:
            mint_modules.validate(source,release,DIAG,digest,session=True)
    elif not preview and any((source/name).exists() for name in ('session-nvidia','canonical')):
        raise ValueError('Select the explicit persistent Canonical profile')
    if driver_id(work/'driver.der') != (source/'bound-driver').read_text().strip():
        raise ValueError('Driver key mismatch')
    return info


def verify_pair(current,previous):
    a,b = [pairing((d/'pair').read_text('ascii')) for d in (current,previous)]
    if (a[:4]!=b[:4] or any(a[i]==b[i] for i in (4,5,6)) or any(digest(current/f)!=digest(previous/f)
            for f in ('owner.der','driver.der','shim.efi','manager.efi'))):
        raise ValueError('These versions do not share the same machine, image and signing identity')

def package_preview(kit, expected, output):
    """One signed preview for its paired ASUS. Never package persistent slots."""
    _package_asus(kit,expected,output,None)


def package_session(kit, expected, output, reviewed, reviewed_return=None, *, stage_from=None):
    if not re.fullmatch(r'stop09-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.txt',reviewed):
        raise ValueError('Expected the exact reviewed shutdown report filename')
    if reviewed_return is not None and not re.fullmatch(r'[0-9a-f]{64}',reviewed_return):
        raise ValueError('Expected the SHA-256 of the independently reviewed closed record')
    if stage_from is not None and (reviewed_return is not None or
            not re.fullmatch(r'(?!0{32}:)[0-9a-f]{32}:[0-9a-f]{64}',stage_from)):
        raise ValueError('Staging needs a distinct prior build and a reviewed receipt digest')
    _package_asus(kit,expected,output,reviewed,reviewed_return,stage_from)


def _package_asus(kit, expected, output, reviewed, reviewed_return=None, stage_from=None):
    session=reviewed is not None
    if os.geteuid()==0 or output.exists() or output.is_symlink():
        raise ValueError('Use an unprivileged builder and a new output path')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work=Path(tmp).resolve()
        info=inspect(work,kit,expected,preview=not session,session=session)
        (work/'token').write_text(info[3])
        layout=(work/'source/profile').read_text().split('\nfinal_layout=')[1].strip()
        (work/'layout').write_text(layout)
        tests=INSTALLER.parent/'tests'
        assets=[*FILES.values(),'owner.der','layout']
        extra=['OwnerRequest','MintSlots']
        helpers=['ProtectedTrial','OwnerTrial']
        main='MintSession' if session else 'MintPreview'
        if session:
            (work/'reviewed').write_text(reviewed,'ascii')
            if stage_from is not None:
                if not (work/'source/mint-bitlocker').is_file() or info[5]==stage_from[:32]:
                    raise ValueError('Side-by-side staging requires a separate protected build')
                (work/'stage-from').write_text(stage_from,'ascii')
                assets.append('stage-from')
            if reviewed_return is not None:
                (work/'reviewed-return').write_text(reviewed_return,'ascii')
                assets.append('reviewed-return')
            (work/'driver-sums').write_bytes(mint_modules.MANIFEST)
            assets.extend(['pair','reviewed','driver-sums',*mint_modules.MODULES])
            extra.extend(['MintSession','MintImageAccess'])
        else:
            assets.extend(['preview','token'])
            helpers.append('MintPreview')
        cmd=['mcs','-sdk:4.7.2','-platform:x64','-warnaserror','-define:OWNER_KEY',
             '-r:System.Net.Http','-r:System.Management','-r:System.Windows.Forms','-r:System.Drawing',
             *[INSTALLER/(s+'.cs') for s in (*SOURCES,*extra)],
             *[tests/(s+'.cs') for s in helpers],
             *['-resource:'+name+','+name for name in assets],
             '-main:'+main,'-out:'+main+'.exe']
        sp.run(cmd,cwd=work,check=True)
        exe=work/(main+'.exe')
        sp.run(['mono',exe,'check-kit'],cwd=work,check=True)
        print('Windows',main,'SHA-256',digest(exe))
        os.link(exe,output)


def package(current, expected, previous, previous_digest, output):
    if os.geteuid()==0 or output.exists() or output.is_symlink():
        raise ValueError('Use an unprivileged builder and a new output path')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work=Path(tmp).resolve()
        a,b=work/'current',work/'previous'
        a.mkdir()
        b.mkdir()
        inspect(a,current,expected)
        inspect(b,previous,previous_digest)
        verify_pair(a,b)
        inputs=[(a/name,name) for name in ('shim.efi','manager.efi','owner.der')]
        for folder in (a,b):
            inputs.extend((folder/path,folder.name+'.'+name) for path,name in
                          [('pair','pair'),('menu.efi','menu'),('direct.efi','linux')])
        tests=INSTALLER.parent/'tests'
        cmd=['mcs','-sdk:4.7.2','-platform:x64','-warnaserror','-define:OWNER_KEY',
             '-r:System.Net.Http','-r:System.Management','-r:System.Windows.Forms','-r:System.Drawing',
             *[INSTALLER/(s+'.cs') for s in (*SOURCES,'OwnerRequest','MintSlots')],
             *[tests/(s+'.cs') for s in ('ProtectedTrial','OwnerTrial','MintTrial')],
             *['-resource:'+str(p)+','+name for p,name in inputs],
             '-main:MintTrial','-out:MintTrial.exe']
        sp.run(cmd,cwd=work,check=True)
        exe=work/'MintTrial.exe'
        sp.run(['mono',exe,'check-kit'],cwd=work,check=True)
        print('Windows qualification kit SHA-256',digest(exe))
        os.link(exe,output)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('current',type=Path)
    parser.add_argument('expected',help='Independent SHA-256 of current SHA256SUMS')
    parser.add_argument('previous',type=Path,nargs='?')
    parser.add_argument('previous_digest',nargs='?',help='Independent SHA-256 of previous SHA256SUMS')
    parser.add_argument('output',type=Path)
    parser.add_argument('--session-report',help='Build the single-PC persistent installer for this reviewed report')
    parser.add_argument('--reviewed-return-sha256',help='Pin one closed record after independent offline review')
    parser.add_argument('--stage-from',help='Pin an active plain session for staging only (build:closed_sha256)')
    args=parser.parse_args()
    if args.session_report is not None and args.previous is None:
        package_session(args.current,args.expected,args.output,args.session_report,
                        args.reviewed_return_sha256,stage_from=args.stage_from)
    elif args.stage_from is not None:
        parser.error('Staging requires a protected session kit and its reviewed report')
    elif args.reviewed_return_sha256 is not None:
        parser.error('A reviewed return applies only to a persistent session kit')
    elif args.session_report is None and args.previous_digest:
        package(args.current,args.expected,args.previous,args.previous_digest,args.output)
    else:
        parser.error('Choose a kernel pair or one persistent session kit and its reviewed report')
