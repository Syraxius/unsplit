"""KVM only. Exercise the installed storage hooks with real temporary block devices.
No host mounts, firmware, keys, guest image input or production fault switches.
"""
import argparse
import concurrent.futures
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'installer/iso'))
from build_guest import binary, copy_modules, native_template, tools

# Boot with one brand new sparse disk. The encrypted variant exercises real
# dm-crypt close ordering with a random throwaway key, not BitLocker unlock.
SETUP = r'''
[ "$(cat /sys/class/dmi/id/product_name)" = UnsplitFault ]
[ "$(cat /sys/class/nvme/nvme0/serial | tr -d ' ')" = UOS-FAULT ]
physical=/dev/nvme0n1
[ "$(/bin/blockdev --getsize64 "$physical")" = 1073741824 ]
writable=$physical
win=$physical
if [ "$cipher" = yes ]; then
    mkdir -p /dev/mapper /run/cryptsetup
    head -c 64 /dev/urandom >/tmp/secret
    DM_DISABLE_UDEV=1 cryptsetup open --type plain --batch-mode --key-size 512 --cipher aes-xts-plain64 \
        --key-file /tmp/secret "$physical" unsplit-host
    mapped=unsplit-host
    win=/dev/dm-0
    [ "$(cat /sys/class/block/dm-0/dm/name)" = "$mapped" ]
    echo "$physical" >/encrypted-device
fi
echo "$win" >/host-device
mkdir -p "$outer" /oldroot /outer
/bin/mkntfs -FQ "$win" >/tmp/format 2>&1 || { cat /tmp/format; exit 1; }
/bin/mount -n --no-canonicalize -t ntfs3 -o rw,sparse,noexec,nosuid,nodev,noatime "$win" "$outer"
mkdir "$dest"
echo "$token" >"$dest/active09"
echo "$token test" >/switch
cp /switch "$dest/switch"
current=201326592
ceiling=$current
floor=16777216
/bin/truncate -s "$current" "$img"
loop=$(/bin/losetup -f --show "$img")
echo "$loop" >/device
/bin/mke2fs -Fq -t ext4 -E lazy_itable_init=0,lazy_journal_init=0 -b 4096 "$loop"
uuid=$(/bin/blkid -p -s UUID -o value "$loop")
printf 'new_uuid=%s\nimage_uuid_hash=%s\n' "$uuid" "$(echo "$uuid" | sha256sum | cut -d' ' -f1)" >>/profile
/bin/mount -n -t ext4 -o rw,noatime,nodiscard "$loop" /newroot
mkdir /newroot/run /newroot/sys /newroot/dev /newroot/proc
reserve=$(( $(/bin/df -B1 --output=avail "$outer" | tail -1) - 134217728 ))
phase=capacity
lab=0
capacity_guard
case "$fault" in
    shutdown-*)
        /bin/mount -n --move /newroot /oldroot
        /bin/mount -n --move "$outer" /outer
        if [ "$fault" = shutdown-busy ]; then
            cd /oldroot
            sleep 60 &
            cd /
        fi
        trap - EXIT
        exec /shutdown poweroff ;;
esac
phase=handoff
for d in run sys dev proc; do
    /bin/mount -n --move "/$d" "/newroot/$d"
    if [ "$fault" = "$d" ]; then echo "INJECT $fault"; exit 1; fi
done
exit 1
'''
CHECK = r'''
    if [ "$outer" = /run/initramfs/outer ] && ! grep -Eq ' (ntfs3|ext4) ' /proc/self/mounts &&
        [ ! -e /sys/class/block/dm-0 ] &&
        [ ! -e "/sys/class/block/$(basename "$(cat /device)")/loop/backing_file" ] &&
        [ "$(/bin/blockdev --getro "$physical")" = 1 ]; then
        echo "PASS released storage"
    fi
'''
CASES = ('budget','bind','protect','run','sys','dev','proc','shutdown-busy','shutdown-probe',
         'shutdown-clean')


def once(text, needle, replacement):
    if text.count(needle)!=1:
        raise RuntimeError('Hook changed '+needle)
    return text.replace(needle,replacement)


def make_fixture(folder,kernel):
    root=folder/'root'
    native_template(root)
    release=kernel.name.removeprefix('vmlinuz-')
    copy_modules(root,release,('nvme','ext4','ntfs3','nls_utf8','loop','dm_crypt','xts','aesni_intel'))
    tools(root,['mkntfs','mke2fs'])
    binary(root,'cryptsetup',shutil.which('cryptsetup'))
    (root/'profile').write_text('lab=1\ntoken=fixture\nrelease='+release+'\n')
    init=(root/'init').read_text().split('field() {')[0]
    (root/'init').write_text(once(init,'    sleep 15',CHECK)+SETUP)
    guard=(root/'capacity').read_text()
    for name,target in (('budget','    [ "$available" -ge "$floor" ]'),
                        ('bind','    /bin/mount -n --bind'),
                        ('protect','    /bin/mount -n -o remount,bind,ro')):
        inject='    if [ "$fault" = '+name+' ]; then echo "INJECT $fault"; exit 1; fi\n'
        guard=once(guard,target,inject+target)
    (root/'capacity').write_text(guard)
    original=(root/'shutdown').read_text()
    for name,line in [('probe','/bin/ntfs-3g.probe --readwrite "$host"'),
                      ('close','    DM_DISABLE_UDEV=1 /bin/cryptsetup close unsplit-host\n')]:
        original=once(original,'\n'+line,'\nif [ "$fault" = shutdown-'+name+
                      ' ]; then echo "INJECT $fault"; exit 1; fi\n'+line)
    (root/'shutdown').write_text(original)
    with (folder/'initrd').open('xb') as out:
        sp.run(['bash','-eo','pipefail','-c',
                'find . -print0 | cpio --null --quiet --owner=0:0 -o -H newc | gzip -1'],
               cwd=root,stdout=out,check=True)


def run(folder,kernel,cipher,fault):
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        with (Path(tmp)/'disk.raw').open('xb') as f:
            f.truncate(1<<30)
        cmd=['qemu-system-x86_64','-no-user-config','-nodefaults','-no-reboot','-machine','q35,accel=kvm',
             '-cpu','host','-m','768','-smp','2','-nic','none','-monitor','none','-display','none',
             '-serial','stdio','-drive','file=disk.raw,if=none,id=nv,format=raw',
             '-device','nvme,serial=UOS-FAULT,drive=nv','-smbios','type=1,product=UnsplitFault',
             '-kernel',kernel,'-initrd',folder/'initrd','-append',
             f'rdinit=/init quiet console=ttyS0 panic=-1 fault={fault} cipher={cipher}']
        held=False
        try:
            data=sp.run(cmd,cwd=tmp,stdout=sp.PIPE,stderr=sp.STDOUT,check=True,timeout=16).stdout.decode(errors='replace')
        except sp.TimeoutExpired as error:
            held=True
            data=(error.stdout or b'').decode(errors='replace')
        if fault=='shutdown-busy':
            ok=held and 'Power-off blocked' in data and 'unmount Linux root (exit 32)' in data
        elif fault=='shutdown-clean':
            ok='UNSPLIT-CLOSED ' in data and 'STOP' not in data
        elif fault.startswith('shutdown-'):
            ok='INJECT '+fault in data and 'STOP 09 shutdown' in data and 'Power-off blocked' not in data
        else:
            ok='INJECT '+fault in data and 'PASS released storage' in data
        if not ok or held!=(fault=='shutdown-busy') or ('UNSPLIT-CLOSED ' in data)!=(fault=='shutdown-clean'):
            raise RuntimeError(f'{cipher} {fault}\n'+data[-1200:])
        print('PASS', 'dm-crypt' if cipher=='yes' else 'plain',fault,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel',type=Path)
    kernel=parser.parse_args().kernel
    if os.geteuid()==0 or kernel.parent!=Path('/boot') or kernel.is_symlink() or not kernel.name.startswith('vmlinuz-'):
        raise ValueError('Use an unprivileged builder with an installed kernel under /boot')
    with tempfile.TemporaryDirectory() as work:
        folder=Path(work)
        make_fixture(folder,kernel)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            jobs=[pool.submit(run,folder,kernel,cipher,fault) for cipher in ('no','yes')
                  for fault in CASES+(('shutdown-close',) if cipher=='yes' else ())]
            for job in jobs:
                job.result()
