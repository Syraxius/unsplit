"""Check the exact kernel, installed root and return probe on disposable NVMe snapshots."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def build(folder):
    from native import extract, metadata, once
    meta = metadata(folder)
    dest = folder/'snapshot'
    dest.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        parent=Path(tmp)/'readback'
        root=extract(folder/'trial.efi',parent)
        init=(root/'init').read_text()
        # Only a simulated disk, no nested NTFS or paired hardware here.
        start=init.index('mkdir "$dir"')
        end=init.index('umask 022')
        init=init[:start]+'''[ "$(cat /sys/class/dmi/id/product_name)" = UnsplitSnapshot ]
while read -r mod; do insmod "$mod"; done </load
sleep 2
[ "$(cat /sys/class/nvme/nvme0/serial | tr -d ' ')" = UNSPLIT-SIM ]
[ "$(/bin/blkid -p -s UUID -o value "$disk")" = "$new_uuid" ]
/bin/mount -n -t ext4 -o ro,noload "$disk" /newroot
/bin/trial-clock /newroot
/bin/umount -n /newroot
/bin/mount -n -t ext4 -o rw,noatime,nodiscard "$disk" /newroot
[ -x /newroot/sbin/init ]
native=
mkdir "$dir"
echo "$disk" >"$dir/device"
''' + init[end:]
        (root/'init').write_text(init)
        p=root/'iso-probe'
        p.write_text(once(p.read_text().replace('systemctl --failed', 'systemctl list-jobs --no-pager\nsystemctl --failed'),'    sync\n','    sync\n    cat "$report" >/dev/ttyS0\n'))
        with (dest/'initrd').open('xb') as out:
            subprocess.run(['bash','-eo','pipefail','-c',
                            'find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 | zstd -q -5'],
                           stdout=out,cwd=root,check=True)
        cmd=(parent/'cmdline').read_text().rstrip(chr(0)).replace('console=tty0','console=tty0 console=ttyS0')
        (dest/'cmdline').write_text(cmd)
        (dest/'uuid').write_text(meta['uuid'])


def has_writable_loop_root(data):
    # findmnt pads columns differently across util-linux versions.
    _, start, report = data.partition(b'UNSPLIT-ISO-PROBE 1')
    report, end, _ = report.partition(b'UNSPLIT-ISO-PROBE COMPLETE')
    if not start or not end:
        return False
    return any(re.fullmatch(rb'/dev/loop0[ \t]+ext4[ \t]+rw(?:,[^\s]+)?', line)
               for line in report.splitlines())


def check_report(data, iso):
    # Console output may include boot progress, colors and login prompts.
    if data.count(b'UNSPLIT-ISO-PROBE 1') != 1 or data.count(b'UNSPLIT-ISO-PROBE COMPLETE') != 1:
        raise ValueError('No unique completed return report')
    report = data.split(b'UNSPLIT-ISO-PROBE 1',1)[1].split(b'UNSPLIT-ISO-PROBE COMPLETE',1)[0]
    lines=report.splitlines()
    if iso=='debian-13.8.0-amd64-netinst.iso':
        units=[b'multi-user.target', b'getty@tty1.service', b'systemd-udevd.service']
        minimal=b'dbus-load=not-found' in lines and b'dbus.service=inactive' in lines
        if (not all(unit+b'=active' in lines for unit in units) or b'Class=user' in lines
                or (not minimal and b'dbus.service=active' not in lines)):
            raise ValueError('Console boot incomplete')
        return 'minimal console (no D-Bus package)' if minimal else 'console'
    if not all(unit+b'=active' in lines for unit in
               [b'graphical.target',b'display-manager.service',b'dbus.service',b'systemd-udevd.service']):
        raise ValueError('Graphical boot incomplete')
    # loginctl reports each session separately. A background manager may
    # still be active while the graphical session is shutting down.
    active = []
    fields = {}
    for line in lines:
        key, _, value = line.partition(b'=')
        if key not in (b'Type', b'Class', b'Active', b'State'):
            fields.clear()
            continue
        if key in fields:
            raise ValueError('Incomplete session record')
        fields[key] = value
        if len(fields) == 4:
            if (fields[b'Type'] in (b'x11', b'wayland') and
                    fields[b'Active'] == b'yes' and fields[b'State'] == b'active'):
                active.append(fields[b'Class'])
            fields.clear()
    if active == [b'greeter'] and b'Class=user' not in lines:
        return 'greeter'
    if (iso.startswith('Fedora-KDE-') and active == [b'user'] and
            lines.count(b'Class=user') == 1 and
            any(b' plasma-setup seat0 ' in line for line in lines)):
        return 'initial setup'
    raise ValueError('Unexpected login session')


def run(directory, snapshot, log):
    from vm import preflight, QEMU, OVMF
    preflight()
    receipt=json.loads((directory/'receipt.json').read_text())
    if (receipt['mode']!='offline-qualification' or receipt['uuid']!=(snapshot/'uuid').read_text()
        or not re.fullmatch(r'vm-[a-z0-9_-]{8}',directory.name)):
        raise ValueError('Pair mismatch')
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        shutil.copyfile(OVMF/'OVMF_VARS_4M.fd',work/'vars.fd')
        args=[QEMU,'-no-user-config','-nodefaults','-no-reboot',
              '-sandbox','on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny',
              '-machine','q35,accel=kvm','-cpu','host','-smp','4','-m','4096',
              '-nic','none','-device','VGA','-display','none','-serial','stdio','-monitor','none',
              '-smbios','type=1,product=UnsplitSnapshot',
              '-drive',f'if=pflash,format=raw,unit=0,file={OVMF}/OVMF_CODE_4M.fd,readonly=on',
              '-drive','if=pflash,format=raw,unit=1,file=vars.fd',
              '-drive','file=/dev/fdset/1,format=raw,snapshot=on,if=none,id=root',
              '-device','nvme,serial=UNSPLIT-SIM,drive=root',
              '-kernel',str(snapshot.resolve().parent/'unsplit/kernel'),
              '-initrd',str(snapshot.resolve()/'initrd'),'-append',(snapshot/'cmdline').read_text()]
        with (directory/'system.raw').open('rb') as disk, log.open('xb') as out:
            fd=disk.fileno()
            subprocess.run(args+['-add-fd',f'fd={fd},set=1'],pass_fds=(fd,),cwd=work,
                           stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,timeout=170,check=True)
        data=log.read_bytes()
        state=check_report(data,receipt['iso'])
        if b'reboot: Restarting system' not in data:
            raise ValueError('Did not observe reboot')
        print(receipt['iso'],state,'returned',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('paths',type=Path,nargs='+')
    p.add_argument('--build',action='store_true')
    args=p.parse_args()
    if args.build:
        for folder in args.paths:
            build(folder)
    else:
        run(*args.paths)
