"""Build the signed, recurring Mint menu for one previously checked plain session.

No Windows volume, system ESP, owner key store or firmware is accessed here.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import uuid

import mint_modules
import mint_secure
from protected_lab import sign, pin, INSTALLER

HERE = Path(__file__).resolve().parent
FAT = '8f185d04345bdb4bc68d23f87a6dc6575301fc89bbf6ae4a0047488c9428ec85'
HIBERNATION = 'd14e1e95868b0bb67c753a33eb6bea95d5c11ee2443121bae68df1fe3cfb763e'
# Debian trixie libhivex-dev 1.3.24-1+b10, x86-64. This build uses the
# library's read-only API and the existing initramfs C runtime.
SERVICING = 'a8db26bcfcb66ac87941c68cedcf1f41d6ef2f2e44470f73a3f8f71c8e771651'
GCONV = {
    'gconv-modules':'ca370833ebc1ec0283a3e6b66cea63d5b1d2e118272e963d2a25c891564aa89d',
    'ISO8859-1.so':'fc07dae1cba2a02ab7f211755ba574d31d7a160b7a39dd3cc098ef34dd2c099f',
    'UTF-16.so':'087c724e3b8cc770ec441332e88d7fad25c1ce18aed3d05781d2df91d134f419',
}


def block(values):
    return ('# GRUB Environment Block\n'+values).ljust(1024,'#').encode('ascii')


LAST = block('us_last=linux\n')
SETTINGS = block('us_mode=remember\nus_default=windows\nus_delay=5\n')


def checked_seed(image, previous, request, expected):
    """Pin a single witnessed handoff. The old session can never issue a new seed."""
    receipt = b'mint-checked '+request
    if (not re.fullmatch('[a-f0-9]{32}',previous) or not uuid.UUID(previous).int or
            not re.fullmatch(rb'Mint-2 '+str(uuid.UUID(image)).encode()+b' '+previous.encode()+
                             rb' (?!0{32} )[0-9a-f]{32} [0-9a-f]{64}\n',request) or
            hashlib.sha256(receipt).hexdigest()!=expected):
        raise ValueError('Expected the exact verified shutdown from the previous Mint build')
    return expected


def replace_once(data, old, new):
    if data.count(old)!=1:
        raise ValueError('Unrecognized signed Mint session hook')
    return data.replace(old,new)


def scripts(diag):
    """Substitute only the ticket source and the post-close witness."""
    files = mint_modules.scripts(diag,True,session=True)
    secure = files['secure-mint']
    start = secure.index(b'check_mint_request() {')
    end = secure.index(b'# A failed mount move',start)
    files['secure-mint'] = secure[:start]+(diag/'mint-auto').read_bytes()+b'\n'+secure[end:]
    files['init'] = replace_once(files['init'], b': >"$dir/mint-console"', b': >"$dir/mint-permanent"')
    shutdown = files['shutdown']
    start = shutdown.index(b'    if [ -f /mint-request ]; then\n        checksum=')
    end = shutdown.index(b'\nfi\nif [ -f /switch ];',start)
    # A missing ticket must stop before writing a fallback receipt.
    shutdown = shutdown[:start]+b'''    phase="save final Mint shutdown receipt"
    [ -f /mint-permanent ] && [ -f /mint-request ] || exit 1
    (printf 'mint-checked '; cat /mint-request) | /bin/sha256sum | cut -d' ' -f1 >/next
    /menu-proof commit /expected
    echo "Unsplit    Shutdown verified."'''+shutdown[end:]
    files['shutdown'] = replace_once(shutdown,b'phase="record checked ext4"',
        b'phase="record checked ext4"\n    [ -f /mint-request ] && [ -f /expected ] || exit 1')
    files['menu-proof'] = (diag/'mint-menu-proof').read_bytes()
    return files


def validate(root,image,release,diag):
    if (release!=mint_modules.KERNEL or not uuid.UUID(image).int or
            not re.fullmatch(r'(?!0{32})[0-9a-f]{32}\n',(root/'mint-build').read_text('ascii')) or
            not re.fullmatch('[0-9a-f]{64}\n',(root/'mint-seed').read_text('ascii')) or
            (root/'last-linux').read_bytes()!=LAST or
            mint_secure.digest(root/'bin/fsck.fat')!=FAT or
            mint_secure.digest(root/'bin/trial-hibernation')!=HIBERNATION or
            mint_secure.digest(root/'bin/mint-servicing')!=SERVICING or
            any(mint_secure.digest(root/'gconv'/name)!=value for name,value in GCONV.items()) or
            (root/'canonical/SHA256SUMS').read_bytes()!=mint_modules.MANIFEST or
            any((root/name).exists() for name in ('mint-bitlocker','migrate','preview-security','preview-incident'))):
        raise ValueError('Unexpected permanent Mint startup profile')
    for name,data in scripts(diag).items():
        path=root/name
        if path.is_symlink() or path.read_bytes()!=data:
            raise ValueError('Invalid permanent Mint startup component '+name)


def install(root,seed,image,release,diag):
    if not re.fullmatch('[a-f0-9]{64}',seed):
        raise ValueError('Expected a checked shutdown digest')
    pin(Path('/usr/sbin/fsck.fat'),root/'bin/fsck.fat',FAT,512<<10)
    (root/'bin/fsck.fat').chmod(0o755)
    (root/'gconv').mkdir()
    for name,value in GCONV.items():
        pin(Path('/usr/lib/x86_64-linux-gnu/gconv')/name,root/'gconv'/name,value,128<<10)
    sp.run(['gcc','-O2','-Wall','-Wextra','-Werror','-fPIE','-pie','-Wl,-z,relro,-z,now',
            '-o',root/'bin/mint-servicing',diag/'mint-servicing.c','-Wl,-Bstatic','-lhivex',
            '-Wl,-Bdynamic'],check=True)
    (root/'mint-seed').write_text(seed+'\n','ascii')
    (root/'last-linux').write_bytes(LAST)
    for name,data in scripts(diag).items():
        path=root/name
        path.write_bytes(data)
        path.chmod(0o755 if name in ('init','shutdown','menu-proof') else 0o644)
        sp.run(['sh','-n',path],check=True)
    validate(root,image,release,diag)


def config(esp,build,slot):
    if (not all(re.fullmatch('[0-9a-f]{32}',i) for i in (build,slot)) or
            len({uuid.UUID(i).int for i in (esp,build,slot)}|{0})!=4):
        raise ValueError('Invalid permanent menu binding')
    text=(HERE/'mint-menu.cfg').read_text('ascii')
    return text.replace('@ESP@',str(uuid.UUID(esp))).replace('@BUILD@',build).replace('@TOKEN@',slot)


def sign_menu(work,esp,build,slot,signer,title=None):
    sys.path.insert(0,str(INSTALLER.parent))
    from installer.build import native_menu
    menu=work/'menu.cfg'
    text=config(esp,build,slot)
    if title is not None:
        if not re.fullmatch('[A-Za-z0-9][ A-Za-z0-9._()+-]{0,55}',title):
            raise ValueError('Invalid distribution name')
        text=text.replace('Linux Mint 22.3 Zena',title).replace('checked Mint image','checked Linux image')
    menu.write_text(text,'ascii')
    checksum=mint_secure.digest(work/'direct.efi')+'  /EFI/Unsplit-'+slot+'/linux.efi\n'
    native_menu(menu,work/'grub.efi',sbat=HERE/'protected.sbat',checksums=checksum,signed_settings=True)
    sign(work,signer,'grub.efi','menu.efi')


def build(base,base_digest,previous,catalog,ticket,receipt,output):
    import mint_package
    if os.geteuid()==0 or mint_secure.digest(previous/'SHA256SUMS')!=catalog:
        raise ValueError('Use a pinned, verified previous session and an unprivileged builder')
    known = {name:sha for sha,name in (line.split('  ') for line in
             (previous/'SHA256SUMS').read_text('ascii').splitlines())}
    for name in ('pair','driver.der'):
        if mint_secure.digest(previous/name)!=known[name]:
            raise ValueError('Previous session files changed')
    esp,part,image,token,release,old,slot=mint_package.pairing((previous/'pair').read_text('ascii'))
    seed=checked_seed(image,old,ticket.read_bytes(),receipt)
    current=previous/'EFI'/('Unsplit-'+slot)
    mint_secure.build(base,base_digest,esp,part,current/'shimx64.efi',current/'mmx64.efi',
                      previous/'driver.der',known['driver.der'],output,
                      session_modules=previous/'drivers',menu_seed=seed)
    info=(output/'pair').read_text('ascii').splitlines()
    if info[1:6]!=[esp,part,image,token,release] or info[6]==old:
        raise ValueError('Wrong signed upgrade target')
    print('Verified menu catalog',mint_secure.digest(output/'SHA256SUMS'))


def package(kit,expected,retired,output,ticket):
    """Bind the Windows operator to the verified menu and a single old file."""
    import mint_package
    if (os.geteuid()==0 or output.exists() or output.is_symlink() or
            not re.fullmatch('[0-9a-f]{64}',retired)):
        raise ValueError('Use a new output and the approved digest of the obsolete Unsplit EFI file')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work=Path(tmp).resolve()
        mint_package.inspect(work,kit,expected,session=True,permanent=True)
        source=work/'source'
        witnessed=b'mint-checked '+ticket.read_bytes()
        if hashlib.sha256(witnessed).hexdigest()!=(source/'mint-seed').read_text().strip():
            raise ValueError('Previous shutdown no longer matches the approved seed')
        # Input only to the disposable tests. The executable carries the hash.
        (work/'witnessed').write_bytes(witnessed)
        layout=(source/'profile').read_text().split('\nfinal_layout=')[1].strip()
        extra={'layout':layout.encode(),'retired':retired.encode(),'driver-sums':mint_modules.MANIFEST,
               'menu.env':SETTINGS,'last.env':LAST,'closed.dat':(source/'mint-seed').read_bytes()}
        for name,data in extra.items():
            (work/name).write_bytes(data)
        tests=INSTALLER.parent/'tests'
        assets=[*mint_package.FILES.values(),'owner.der','pair',*extra,*mint_modules.MODULES]
        units=(*mint_package.SOURCES,'OwnerRequest','MintSlots','MintImageAccess','MintMenu')
        cmd=['mcs','-sdk:4.7.2','-platform:x64','-warnaserror','-define:OWNER_KEY',
             '-r:System.Net.Http','-r:System.Management','-r:System.Windows.Forms','-r:System.Drawing',
             *[INSTALLER/(s+'.cs') for s in units],tests/'ProtectedTrial.cs',tests/'OwnerTrial.cs',
             *['-resource:'+name+','+name for name in assets]]
        sp.run([*cmd,tests/'MintMenuTests.cs','-main:MintMenuTests','-out:Verify.exe'],cwd=work,check=True)
        sp.run(['mono','Verify.exe'],cwd=work,check=True)
        sp.run([*cmd,'-main:MintMenu','-out:Menu.exe'],cwd=work,check=True)
        sp.run(['mono','Menu.exe','check-kit'],cwd=work,check=True)
        print('Windows operator SHA-256',mint_secure.digest(work/'Menu.exe'))
        os.link(work/'Menu.exe',output)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('base','base_digest','previous','catalog','ticket','receipt','output'):
        parser.add_argument(name,type=str if name in ('base_digest','catalog','receipt') else Path)
    build(**vars(parser.parse_args()))
