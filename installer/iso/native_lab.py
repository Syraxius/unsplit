"""Exercise the native installer on an isolated disposable GPT/NTFS disk under OVMF."""
import argparse
import json
from pathlib import Path
import shutil
import socket
import subprocess
import time
import uuid

from build_guest import tools
from vm import GIB, QEMU, OVMF, preflight

SETUP = """#!/bin/busybox sh
set -eu
export PATH=/bin
busybox --install -s /bin 2>/dev/null || :
trap 'echo FIXTURE-STOP; poweroff -f' EXIT
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
[ "$$" = 1 ]
[ "$(cat /sys/class/dmi/id/product_name)" = UnsplitFixture ]
while read -r mod; do insmod "$mod"; done </load
sleep 2
. /profile
for c in /sys/class/nvme/nvme*; do
    case "$(tr -d ' ' <"$c/serial")" in
        UOS-LAB) disk=/dev/${c##*/}n1p2 ;;
        UOS-COPY) copy=/dev/${c##*/}n1 ;;
        *) exit 1 ;;
    esac
done
[ "$(blkid -p -s UUID -o value "$copy")" = "$new_uuid" ]
dest=/newroot/UnsplitOS-$token
if grep -q -- '-check' /proc/cmdline; then
    /bin/mount -t ntfs3 -o ro "$disk" /newroot
    [ ! -e "$dest/active09" ]
    [ ! -e "$dest/restart.req" ]
    if [ -f /restart.req ]; then
        if [ -f /app-menu ]; then
            grep -q "^mint-checked Mint-Menu-1 $new_uuid " "$dest/closed"
            echo "MENU-PROOF $(sha256sum "$dest/closed" | cut -d' ' -f1)"
        else
            cmp -s /restart.req "$dest/switch"
            { printf 'ext4-checked '; cat /restart.req; } | cmp -s - "$dest/closed"
        fi
    else
        [ "$(cat "$dest/closed")" = "$new_uuid" ]
    fi
    ceiling=$(( ($(blockdev --getsize64 "$disk") - reserve) / 1073741824 * 1073741824 ))
    [ "$ceiling" -gt "$cap" ]
    [ "$(stat -c %s "$dest/system.raw")" = "$ceiling" ]
    allocated=$(( $(stat -c %b "$dest/system.raw") * 512 ))
    [ "$allocated" -lt "$ceiling" ]
    /bin/e2fsck -fn "$dest/system.raw"
    /bin/dumpe2fs -h "$dest/system.raw" >/tmp/header
    inner=$(( $(awk '/^Free blocks:/ {print $3}' /tmp/header) * 4096 ))
    outer=$(/bin/df -B1 --output=avail /newroot | tail -1)
    echo "POOL ceiling=$ceiling allocated=$allocated inner=$inner outer=$outer margin=$((outer-inner))"
    [ "$((outer-inner))" -ge "$reserve" ]
    if grep -qw second-check /proc/cmdline; then
        # Release the simulated download before retrying the remembered OS.
        /bin/umount /newroot
        /bin/mount -t ntfs3 -o rw,sparse "$disk" /newroot
        rm "$dest/closed" /newroot/download
        sync
    fi
    if grep -qw first-check /proc/cmdline; then
        /bin/umount /newroot
        /bin/mount -t ntfs3 -o rw,sparse "$disk" /newroot
        # Simulate a Windows download taking space between Linux boots.
        rm "$dest/closed"
        dd if=/dev/zero of=/newroot/download bs=1048576 count=4096
        sync
    fi
else
    [ -z "$(/bin/blkid -p -o value -s TYPE "$disk")" ]
    /bin/mkntfs -FQ "$disk"
    /bin/mount -t ntfs3 -o rw,sparse "$disk" /newroot
    mkdir -p /newroot/Users /newroot/Windows/System32 "$dest"
    if [ -f /restart.req ]; then
        mkdir /newroot/Windows/System32/config
        cp /SYSTEM /SOFTWARE /newroot/Windows/System32/config/
        if [ -f /app-menu ]; then
            cp /restart.req "$dest/closed"
        else
            cp /restart.req "$dest/"
            cp /restart.req "$dest/switch"
        fi
    fi
    echo "$token" >"$dest/complete"
    /bin/cp --sparse=always "$copy" "$dest/system.raw"
    [ "$(stat -c %s "$dest/system.raw")" = "$cap" ]
fi
/bin/umount /newroot
echo FIXTURE-OK
poweroff -f
"""


def machine():
    return [QEMU,'-no-user-config','-nodefaults','-no-reboot','-machine','q35,accel=kvm',
            '-cpu','host','-smp','4','-m','4096','-nic','none','-monitor','none',
            '-display','none','-serial','stdio','-device','VGA',
            '-sandbox','on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny',
            '-drive','file=disk.raw,format=raw,if=none,id=os',
            '-device','nvme,serial=UOS-LAB,drive=os,bootindex=1']


def fixture(work, source, name, *, restart=None, app_menu=False):
    if not (work/'fixture.gz').exists():
        root=work/'fixture'
        (root/'bin').mkdir(parents=True)
        tools(root,['mkntfs','cp'])
        if app_menu:
            (root/'app-menu').touch()
        if restart:
            for item in ('SYSTEM', 'SOFTWARE', 'restart.req'):
                shutil.copyfile(restart/item, root/item)
        (root/'init').write_text(SETUP)
        (root/'init').chmod(0o755)
        with (work/'fixture.gz').open('xb') as out:
            out.write((source/'ramdisk').read_bytes())
            subprocess.run(['bash','-eo','pipefail','-c',
                            'find . -print0 | cpio --quiet --null --owner=0:0 -o -H newc | gzip -1'],
                           cwd=root,stdout=out,check=True)
    log=work/(name+'.log')
    with (source/'system.raw').open('rb') as disk, log.open('xb') as out:
        subprocess.run(machine()+['-smbios','type=1,product=UnsplitFixture',
            '-add-fd',f'fd={disk.fileno()},set=1','-drive','file=/dev/fdset/1,format=raw,if=none,id=copy,readonly=on',
            '-device','nvme,serial=UOS-COPY,drive=copy','-kernel',source/'kernel',
            '-initrd','fixture.gz','-append','console=ttyS0 quiet panic=5 rdinit=/init '+name],
            cwd=work,stdout=out,stderr=out,check=True,pass_fds=(disk.fileno(),),timeout=300)
    if b'FIXTURE-OK' not in log.read_bytes():
        raise RuntimeError('Check '+str(log))


def create(work, source, efi):
    repo=Path(__file__).resolve().parents[2]
    for f in (efi, *(source/n for n in ('manifest','system.raw','kernel','ramdisk'))):
        if not f.is_file() or f.is_symlink():
            raise ValueError('Use ordinary files from a trusted test conversion')
    fields=(source/'manifest').read_text().splitlines()
    guid=str(uuid.uuid4())
    with (work/'disk.raw').open('xb') as d:
        d.truncate((int(fields[4])+96)*GIB)
    subprocess.run(['sfdisk','--no-reread','disk.raw'],input=(
        'label: gpt\nstart=2048,size=262144,type=U\ntype=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid='+guid+'\n').encode(),
        cwd=work,stdout=subprocess.DEVNULL,check=True)
    def run(*cmd):
        subprocess.run(cmd,cwd=work,check=True,stdout=subprocess.DEVNULL)
    run('mkfs.vfat','-C','esp.fat','131072')
    root='/EFI/UnsplitOS/os01'
    run('mmd','-i','esp.fat','::/EFI','::/EFI/BOOT','::/EFI/UnsplitOS','::'+root)
    espid=subprocess.check_output(['sfdisk','--part-uuid','disk.raw','1'],cwd=work).strip().lower()
    run('mcs','-sdk:4.7.2','-warnaserror','-r:System.Net.Http','-r:System.Management','-r:System.Windows.Forms','-r:System.Drawing',
        '-out:NativeTests.exe',repo/'tests/NativeTests.cs',
        *(repo/'installer'/(n+'.cs') for n in ('Storage','MintMedia','Firmware','Migration','Management','Capacity','Native','Brand','RestartRequest','ProtectedSetup')))
    run('mono','NativeTests.exe','--emit',source,efi,espid.decode(),guid,work)
    run('mcopy','-i','esp.fat','paired.efi','::/EFI/BOOT/BOOTX64.EFI')
    run('mcopy','-i','esp.fat','ready.env','checksums',source/'kernel',source/'ramdisk','::'+root+'/')
    # Rehearse the actual hidden trial slot. No keyboard selection on first boot.
    run('mren','-i','esp.fat','::'+root+'/ready.env','::'+root+'/hidden.env')
    (work/'once.env').write_bytes(b'# GRUB Environment Block\nus_once=01\n'.ljust(1024,b'#'))
    run('mcopy','-i','esp.fat','once.env','menu.env','::/EFI/UnsplitOS/')
    with (work/'disk.raw').open('r+b') as disk, (work/'esp.fat').open('rb') as fat:
        disk.seek(1048576)
        shutil.copyfileobj(fat,disk)
    shutil.copyfile(OVMF/'OVMF_VARS_4M.fd',work/'vars.fd')
    fixture(work,source,'setup')


def graphical_menu(screen):
    pixels=screen.read_bytes()
    return (pixels.count(bytes.fromhex('64dfc9'))>4000 and
            pixels.count(bytes.fromhex('101b2a'))>100000)


def change_settings(work, qmp):
    # The third run remembered Linux. Reach Settings, disable the countdown,
    # then choose a fixed Linux default after GRUB reloads the menu.
    keys=('down','ret','end','ret','down','ret','down','down','ret')
    for i,key in enumerate(keys):
        qmp('send-key',keys=[{'type':'qcode','data':key}])
        time.sleep(.6)
        frame=work/f'settings-{i}.ppm'
        qmp('screendump',filename=frame.name)
        if not graphical_menu(frame):
            raise RuntimeError('Lost graphical theme. Check '+str(frame))


def boot(work, name):
    log=work/(name+'.log')
    with log.open('xb') as out, subprocess.Popen(machine()+[
            '-drive',f'if=pflash,format=raw,unit=0,file={OVMF}/OVMF_CODE_4M.fd,readonly=on',
            '-drive','if=pflash,format=raw,unit=1,file=vars.fd',
            '-qmp','unix:qmp.sock,server=on,wait=off'],cwd=work,stdout=out,stderr=out) as proc:
        try:
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(30)
                for _ in range(60):
                    try:
                        sock.connect(str(work/'qmp.sock'))
                        break
                    except (FileNotFoundError,ConnectionRefusedError):
                        time.sleep(.2)
                stream=sock.makefile('rb')
                assert 'QMP' in json.loads(stream.readline())
                def qmp(cmd,**args):
                    sock.sendall(json.dumps(dict(execute=cmd,arguments=args)).encode()+b'\n')
                    while True:
                        msg=json.loads(stream.readline())
                        if 'error' in msg: raise RuntimeError(str(msg))
                        if 'return' in msg: return
                qmp('qmp_capabilities')
                # A graphics boot has no serial GRUB banner. Wait for the
                # teal selection bar on the blue surface before sending keys.
                screen=work/(name+'-menu.ppm')
                for _ in range(100):
                    time.sleep(.2)
                    qmp('screendump',filename=screen.name)
                    if graphical_menu(screen):
                        break
                else:
                    raise ValueError('Missing graphical menu. Check '+str(screen))
                time.sleep(.3)
                qmp('screendump',filename=screen.name)
                if name=='settings':
                    change_settings(work,qmp)
                    qmp('quit')
                    proc.wait(timeout=10)
                    return
                for key in (['down','ret'] if name=='second' else []):
                    qmp('send-key',keys=[{'type':'qcode','data':key}])
                    time.sleep(.4)
                for i in range(80):
                    if proc.poll() is not None: break
                    if i in (3,18): qmp('screendump',filename=name+str(i)+'.ppm')
                    if i==32:
                        qmp('screendump',filename=name+'-login.ppm')
                        qmp('send-key',keys=[{'type':'qcode','data':k} for k in ['ctrl','alt','delete']])
                        break
                    time.sleep(1)
                proc.wait(timeout=90)
        finally:
            if proc.poll() is None: proc.kill()
    data=log.read_bytes()
    # The offline fixture checks the fresh Linux shutdown receipt on disk.
    if proc.returncode or b'STOP 09' in data or b'UNSPLIT-STOP' in data:
        raise ValueError('Boot failed. Check '+str(log))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('efi',type=Path)
    p.add_argument('results',type=Path)
    args=p.parse_args()
    preflight()
    args.results.mkdir(mode=0o700)
    work=args.results.resolve()
    source=args.source.resolve()
    if not (source/'manifest').is_file() or (source/'manifest').stat().st_size>1024:
        raise ValueError('Expected a test manifest')
    size=int((source/'manifest').read_text().splitlines()[4])
    if not 16<=size<=128 or shutil.disk_usage(work).free < (size+8)*GIB:
        raise OSError('Insufficient scratch space')
    create(work,source,args.efi.resolve())
    free=[]
    # The first and third selections are automatic. Only the second uses the keyboard.
    for i in ('first','second','third'):
        boot(work,i)
        fixture(work,source,i+'-check')
        report=(work/(i+'-check.log')).read_text()
        free.append(int(report.split('POOL ceiling=')[1].split('inner=')[1].split()[0]))
        fat='disk.raw@@1048576'
        base='::/EFI/UnsplitOS/'
        settings=subprocess.check_output(['mtype','-i',fat,base+'menu.env'],cwd=work)
        if i=='first':
            if b'\nus_last=windows\n' not in settings:
                raise RuntimeError('Trial changed the regular selection.')
            data=subprocess.check_output(['mtype','-i',fat,base+'once.env'],cwd=work)
            if b'\nus_once=consumed\n' not in data:
                raise RuntimeError('Boot request was not consumed.')
            subprocess.run(['mren','-i',fat,base+'os01/hidden.env',base+'os01/ready.env'],cwd=work,check=True)
        elif b'\nus_last=01\n' not in settings:
            raise RuntimeError('Linux selection was not saved.')
        print('PASS UEFI, Linux, shutdown and offline check',i,flush=True)
    if free[0]-free[1]<GIB or free[2]-free[1]<GIB:
        raise RuntimeError('Linux did not adjust to host usage and release.')
    print('PASS shared free bytes before, during and after host allocation:',free)
    boot(work,'settings')
    prefs=subprocess.check_output(['mtype','-i',fat,base+'menu.env'],cwd=work).splitlines()
    if not {b'us_default=01',b'us_mode=fixed',b'us_delay=-1'}.issubset(prefs):
        raise RuntimeError('Settings did not persist.')
    print('PASS graphical settings, no countdown and fixed Linux default')
