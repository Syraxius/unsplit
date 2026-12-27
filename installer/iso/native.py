"""Build a single, machine-paired qualification UKI. Never install firmware from here."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

HERE=Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/'diagnostic'))
from repack_shutdown import extract, manifest
from standalone import digest
from export_trial import pinned

def once(text, before, after):
    if text.count(before)!=1:
        raise ValueError('Unexpected boot template: '+before)
    return text.replace(before,after)


def metadata(source):
    meta=json.loads((source/'metadata.json').read_text())
    if (not pinned(meta) or meta['capacity_gib']!=20
            or str(uuid.UUID(meta['uuid']))!=meta['uuid']):
        raise ValueError('Not a pinned deployment')
    assets=source/'unsplit'
    if not all(re.fullmatch('[a-zA-Z0-9_.+-]+',name) for name in meta['assets']):
        raise ValueError('Bad asset label')
    if (any(p.is_symlink() or not p.is_file() for p in assets.iterdir())
            or {p.name:digest(p) for p in assets.iterdir()}!=meta['assets']):
        raise ValueError('Incomplete extraction')
    return meta


RUNTIME="""mkdir -p /run/systemd/system/sysinit.target.wants
cp /iso-probe /run/iso-probe
cat >/run/systemd/system/unsplit-iso-probe.service <<'UNIT'
[Unit]
Description=Unsplit hardware qualification and return to Windows
DefaultDependencies=no
FailureAction=reboot
After=systemd-remount-fs.service
Before=sysinit.target
Conflicts=shutdown.target
Before=shutdown.target
[Service]
Type=simple
ExecStart=/bin/sh /run/iso-probe
RuntimeMaxSec=110
TimeoutStopSec=5
UNIT
ln -s ../unsplit-iso-probe.service /run/systemd/system/sysinit.target.wants/unsplit-iso-probe.service
"""


def adapt(root, source, meta):
    # Start with the paired read/write path. Preserve the disk fingerprint,
    # NTFS safety checks, ext4 checks, session guard and shutdown protocol.
    for name in ['capacity','migrate','mint-handoff','mint-profile','mint-start']:
        (root/name).unlink()
    assets=source/'unsplit'
    release=(assets/'release').read_text().strip()
    if not re.fullmatch(r'[0-9][a-zA-Z0-9_.+-]{5,90}',release):
        raise ValueError('Unknown kernel')
    if release.encode() not in (assets/'kernel').read_bytes()[:65536]:
        raise ValueError('Kernel version mismatch')
    (root/'kernel.sha256').write_text(digest(assets/'kernel')+'\n')
    shutil.rmtree(root/'modules')
    (root/'modules').mkdir()
    modules=[]
    for name in (assets/'load').read_text().splitlines():
        if name not in meta['assets'] or not re.fullmatch(r'[a-zA-Z0-9_+-]+\.ko(\.xz|\.zst|\.gz)?',name):
            raise ValueError('Invalid driver')
        output=root/'modules'/(name.split('.')[0]+'.ko')
        with output.open('xb') as f:
            command={'.zst':['zstd','-qdc'],'.xz':['xz','-dc'],'.gz':['gzip','-dc'],'.ko':['cat']}
            subprocess.run(command[Path(name).suffix]+[assets/name],stdout=f,check=True)
        if b'vermagic='+release.encode()+b' ' not in output.read_bytes():
            raise ValueError('Mismatched module '+name)
        modules.append('/modules/'+output.name)
    if not all('/modules/'+name+'.ko' in modules for name in ['nvme','ntfs3']):
        raise ValueError('Missing physical storage driver')
    (root/'load').write_text(''.join(m+'\n' for m in modules))
    profile=dict(line.split('=',1) for line in (root/'profile').read_text().splitlines())
    if profile['lab']!='0' or profile['reuse_only']!='1' or not profile['final_layout']:
        raise ValueError('Expected the physical post-migration pair')
    profile.update(token=meta['sha256'],new_uuid=meta['uuid'],release=release,
                   image_uuid_hash=hashlib.sha256((meta['uuid']+'\n').encode()).hexdigest())
    (root/'profile').write_text(''.join(f'{k}={v}\n' for k,v in profile.items()))
    shutil.copyfile(HERE/'probe',root/'iso-probe')
    init=(root/'init').read_text()
    init=once(init,'cap=137438953472','cap=21474836480')
    init=once(init,'if [ "$#" = 7 ] && [ -f /reclaimed ]; then',
              '[ "$#" = 7 ] && [ -f /reclaimed ] || stop "Expected the reclaimed disk."\nif [ "$#" = 7 ] && [ -f /reclaimed ]; then')
    start=init.index('cp /unsplit-check.timer')
    end=init.index('if [ -n "$native" ]; then',start)
    init=init[:start]+RUNTIME+init[end:]
    if meta['mode']=='installed-vm-rehearsal':
        init=once(init, 'trap cleanup EXIT', 'trap cleanup EXIT\n[ "$lab" = 1 ] || stop "Simulator only"')
        p=root/'iso-probe'
        p.write_text(once(p.read_text(), 'console_only=no', 'console_only=yes')
                     .replace('display-manager.service','getty@tty1.service')
                     .replace('graphical.target','multi-user.target')
                     .replace('loginctl list-sessions --no-legend --no-pager',
                              'echo "dbus-load=$(systemctl show dbus.service -p LoadState --value)"\n'
                              'loginctl list-sessions --no-legend --no-pager'))
    for name,script in [('init',init),('shutdown',(root/'shutdown').read_text())]:
        text=script.replace('/Unsplit-$token','/UnsplitIso-$token').replace('mint.ext4','system.raw')
        text=text.replace('Mint','Linux')
        (root/name).write_text(text)
        subprocess.run(['sh','-n',root/name],check=True)
    if meta['iso'].startswith('Fedora-'):
        import fedora
        fedora.install(root, once)
    return release


def build(seed, expected, source, output):
    if output.exists() or seed.is_symlink() or digest(seed)!=expected:
        raise ValueError('Output exists or unverified paired UKI')
    meta=metadata(source)
    with tempfile.TemporaryDirectory() as work:
        base=Path(work)
        root=extract(seed,base/'old')
        release=adapt(root,source,meta)
        with (base/'initrd').open('wb') as out:
            subprocess.run(['bash','-eo','pipefail','-c',
                            'find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 | zstd -q -5'],
                           stdout=out,cwd=root,check=True)
        cmd=(base/'old/cmdline').read_text().rstrip(chr(0))
        cmd+=' systemd.mask=NetworkManager.service systemd.mask=systemd-networkd.service'
        cmd+=' systemd.mask=systemd-timesyncd.service systemd.mask=systemd-firstboot.service'
        cmd+=' systemd.unit=graphical.target systemd.firstboot=no'
        cmd+=' systemd.mask=systemd-boot-update.service systemd.mask=systemd-pstore.service'
        if 'efi=noruntime' not in cmd.split() or 'fstab=no' not in cmd.split():
            raise ValueError('Missing boot restrictions')
        linux=source/'unsplit/kernel'
        subprocess.run(['ukify','build','--config=/dev/null','--no-sign-kernel',
                        '--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub','--linux',linux,
                        '--initrd',base/'initrd','--uname',release,'--cmdline',cmd,
                        '--os-release','ID=unsplit\nNAME="Unsplit ISO trial"\n',
                        '--output',base/'trial.efi'],check=True)
        check=extract(base/'trial.efi',base/'check')
        if manifest(check)!=manifest(root) or digest(check.parent/'linux')!=digest(linux):
            raise ValueError('UKI readback failed')
        with output.open('xb') as out:
            out.write((base/'trial.efi').read_bytes())
        print(meta['iso'],release,digest(output))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('seed',type=Path)
    p.add_argument('expected',help='Independent SHA-256 of trusted private seed')
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    build(args.seed,args.expected,args.source,args.output)
