"""Exercise the real ext4/loop/NTFS shutdown with an isolated synthetic NVMe."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from native import digest, extract, metadata, once
from snapshot import check_report, has_writable_loop_root
from vm import GIB, QEMU, OVMF, preflight


def make_host(work, source, meta):
    # The host is a new file, never a caller-selected target. No host mounts.
    if shutil.disk_usage(work).free < 26*GIB:
        raise OSError('Need 26 GiB scratch space')
    image=source/'system.raw'
    if image.is_symlink() or not image.is_file() or image.stat().st_size!=20*GIB:
        raise ValueError('Expected a fresh 20 GiB lab image')
    with (work/'windows.ntfs').open('xb') as f:
        f.truncate(24*GIB)
    subprocess.run(['mkntfs','-FQ','windows.ntfs'],cwd=work,check=True,stdout=subprocess.DEVNULL)
    (work/'complete').write_text(meta['sha256']+'\n')
    for name in [work/'complete', image]:
        subprocess.run(['ntfscp','windows.ntfs',name.resolve(),'/'+name.name],cwd=work,check=True)


def test_boot(work, assets, meta, receipt, log):
    parent=work/'loader'
    root=extract(assets/'trial.efi',parent)
    fedora = receipt['iso'].startswith('Fedora-')
    checker = root/'bin/fsck.unsplit'
    if fedora != checker.is_file():
        raise ValueError('Missing or unexpected filesystem checker')
    script=(root/'init').read_text()
    # No real GPT, Windows files, AC adapter or firmware variables are available.
    # Reject anything other than this specific simulator and its synthetic serial.
    script=once(script,'model=UnsplitLab08','model=UnsplitNestedTest')
    script=once(script,'cap=268435456','cap=21474836480')
    script=once(script,'win=$disk\'p3\'','win=$disk')
    script=once(script,'dest="$host/UnsplitIso-$token"','dest="$host"')
    a=script.index('reclaimed=0')
    b=script.index('on_ac() {',a)
    script=script[:a]+'''[ "$lab" = 1 ]
[ "$(cat /sys/class/nvme/nvme0/serial | tr -d ' ')" = NESTED-TEST ]
[ "$#" = 1 ]
/bin/blockdev --setro "$disk"
reclaimed=1
''' + script[b:]
    (root/'init').write_text(script)
    profile=dict(line.split('=',1) for line in (root/'profile').read_text().splitlines())
    if (profile.get('lab')!='0' or profile.get('token')!=meta['sha256']
            or profile.get('new_uuid')!=meta['uuid']
            or digest(parent/'linux')!=meta['assets']['kernel']):
        raise ValueError('Boot image is not paired to these assets')
    profile.update(lab='1',new_uuid=receipt['uuid'],
                   image_uuid_hash=hashlib.sha256((receipt['uuid']+'\n').encode()).hexdigest())
    (root/'profile').write_text(''.join(f'{key}={value}\n' for key,value in profile.items()))
    shutdown=root/'shutdown'
    if fedora:
        checker.write_text(checker.read_text().replace("nvme0n1p3","nvme0n1").replace("/outer/UnsplitIso-$token/","/outer/"))
    shutdown.write_text(shutdown.read_text().replace('nvme0n1p3','nvme0n1').replace('/outer/UnsplitIso-$token/','/outer/'))
    probe=root/'iso-probe'
    # Let the simulated UART drain before systemd shuts down the serial console.
    probe.write_text(once(probe.read_text(),'    sync\n','    sync\n    cat "$report" >/dev/ttyS0\n    sleep 2\n'))
    with (work/'initrd').open('xb') as out:
        subprocess.run(['bash','-eo','pipefail','-c',
                        'find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 | zstd -q -5'],
                       stdout=out,cwd=root,check=True)
    cmd=(parent/'cmdline').read_text().rstrip(chr(0)).replace('console=tty0','console=tty0 console=ttyS0')
    shutil.copyfile(OVMF/'OVMF_VARS_4M.fd',work/'vars.fd')
    args=[QEMU,'-no-user-config','-nodefaults','-no-reboot',
          '-sandbox','on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny',
          '-machine','q35,accel=kvm','-cpu','host','-smp','4','-m','4096',
          '-nic','none','-device','VGA','-display','none','-serial','stdio','-monitor','none',
          '-smbios','type=1,product=UnsplitNestedTest',
          '-drive',f'if=pflash,format=raw,unit=0,file={OVMF}/OVMF_CODE_4M.fd,readonly=on',
          '-drive','if=pflash,format=raw,unit=1,file=vars.fd',
          '-drive','file=windows.ntfs,format=raw,if=none,id=outer',
          '-device','nvme,serial=NESTED-TEST,drive=outer',
          '-kernel','loader/linux','-initrd','initrd','-append',cmd]
    with log.open('xb') as out:
        subprocess.run(args,cwd=work,stdin=subprocess.DEVNULL,stdout=out,
                       stderr=subprocess.STDOUT,timeout=210,check=True)
    data=log.read_bytes()
    if (b'PASS 09 - clean ext4, loop detached, NTFS closed' not in data
            or b'reboot: Restarting system' not in data or b'STOP 09' in data):
        raise RuntimeError('Missing clean shutdown and restart')
    if fedora and b'Unsplit checker ready, SELinux enforcing' not in data:
        raise RuntimeError('No SELinux checker evidence')
    if not has_writable_loop_root(data) or b'UNSPLIT 09    Checking ext4' not in data:
        raise RuntimeError('No writable loop root or final ext4 check')
    if b'active09' in subprocess.check_output(['ntfsls','windows.ntfs'],cwd=work):
        raise ValueError('Session still active')
    if subprocess.check_output(['ntfscat','windows.ntfs','/closed'],cwd=work)!=(receipt['uuid']+'\n').encode():
        raise ValueError('No closure record')
    print(receipt['iso'],check_report(data,receipt['iso']),'NTFS closed')


def run(assets,source,log):
    import uuid
    preflight()
    meta=metadata(assets)
    uki=assets/'trial.efi'
    checksum=digest(uki)
    receipt=json.loads((source/'receipt.json').read_text())
    if (any(meta[k]!=receipt[k] for k in ['iso','sha256','mode','capacity_gib']) or
            str(uuid.UUID(receipt['uuid']))!=receipt['uuid']):
        raise ValueError('Wrong source')
    with tempfile.TemporaryDirectory(dir=source) as tmp:
        work=Path(tmp).resolve()
        make_host(work,source,meta)
        test_boot(work,assets,meta,receipt,log)
    if digest(uki)!=checksum:
        raise ValueError('Boot image changed during testing')
    if receipt['mode']!='offline-qualification':
        return  # Converted VM rehearsals never produce a physical staging receipt.
    proof=assets/'trial.efi.nested'
    expected='UNSPLIT-NESTED-1 '+checksum+'\n'
    if proof.is_symlink() or (proof.exists() and proof.read_bytes()!=expected.encode()):
        raise ValueError('Conflicting proof for boot image')
    if not proof.exists():
        with proof.open('x') as file:
            file.write(expected)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assets',type=Path)
    parser.add_argument('source',type=Path)
    parser.add_argument('log',type=Path)
    args=parser.parse_args()
    run(args.assets,args.source,args.log)
