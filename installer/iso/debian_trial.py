"""Rehearse Debian's own whole-disk partitioner inside the disposable VM."""
import argparse
import gzip
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from vm import command, OVMF, preflight, target, validate

# Debian CD signing key DF9B9C49EAA9298432589D76DA87E80D6294BE9B.
SHA256 = '3770c7a54890f7574a68a8b402e553806a81d6bccfb379554caad3a9a857931e'
# Embedded only in the throwaway guest initrd. Refuse other machines and
# never make an interactive user or configure password / network access.
PRESEED = b"""d-i debian-installer/locale string en_US.UTF-8
d-i keyboard-configuration/xkb-keymap select us
d-i netcfg/enable boolean false
d-i netcfg/get_hostname string unsplit-debian
d-i netcfg/get_domain string localdomain
d-i hw-detect/load_firmware boolean false
d-i apt-setup/use_mirror boolean false
d-i apt-setup/services-select multiselect
d-i passwd/root-password-crypted password *
d-i passwd/make-user boolean false
d-i clock-setup/utc boolean true
d-i time/zone string Etc/UTC
d-i clock-setup/ntp boolean false
d-i partman/early_command string test "$(cat /sys/class/dmi/id/product_name)" = UnsplitInstallerVM && test "$(cat /sys/block/vda/serial)" = UNSPLIT-NEW && test "$(cat /sys/block/vda/size)" = 33554432 && test ! -b /dev/vda1 && test "$(cat /sys/block/sr0/ro)" = 1 || poweroff -f
d-i partman-auto/disk string /dev/vda
d-i partman-auto/method string regular
d-i partman-auto/choose_recipe select atomic
d-i partman/default_filesystem string ext4
d-i partman-partitioning/confirm_write_new_label boolean true
d-i partman/choose_partition select finish
d-i partman/confirm boolean true
d-i partman/confirm_nooverwrite boolean true
d-i pkgsel/run_tasksel boolean false
d-i pkgsel/include string dbus
d-i pkgsel/upgrade select none
popularity-contest popularity-contest/participate boolean false
d-i grub-installer/only_debian boolean true
d-i grub-installer/bootdev string /dev/vda
d-i grub-installer/force-efi-extra-removable boolean true
d-i debian-installer/add-kernel-opts string console=ttyS0,115200
d-i preseed/late_command string echo UNSPLIT-DEBIAN-INSTALLED >/dev/ttyS0
d-i finish-install/reboot_in_progress note
"""


def prepare(work, media):
    with (work/'preseed.cfg').open('xb') as out:
        out.write(PRESEED)
    subprocess.run(['xorriso','-osirrox','on','-indev','/proc/self/fd/'+str(media.fileno()),
                    '-extract','/install.amd/vmlinuz','linux',
                    '-extract','/install.amd/initrd.gz','base.gz'],
                   pass_fds=(media.fileno(),),cwd=work,check=True)
    with (work/'initrd').open('xb') as out, gzip.open(work/'base.gz','rb') as source:
        shutil.copyfileobj(source,out)
        subprocess.run(['cpio','--quiet','--owner=0:0','-o','-H','newc'],cwd=work,
                       input=b'preseed.cfg\n',stdout=out,check=True)
    shutil.copyfile(OVMF/'OVMF_VARS_4M.fd',work/'uefi.fd')
    target(work,16)


def console(args):
    args[args.index('-serial')+1]='stdio'
    args[args.index('-display')+1]='none'
    return args


def install(iso, parent):
    preflight()
    with os.fdopen(os.open(iso,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as media:
        validate(media,SHA256)
        work=Path(tempfile.mkdtemp(dir=parent,prefix='vendor-')).resolve()
        print(work,flush=True)
        prepare(work,media)
        args=console(command(media.fileno()))
        args.extend(['-kernel','linux','-initrd','initrd','-append',
                     'auto=true priority=critical DEBIAN_FRONTEND=text console=ttyS0,115200 --- console=ttyS0,115200'])
        with (work/'install.log').open('xb') as out:
            subprocess.run(args,cwd=work,pass_fds=(media.fileno(),),stdin=subprocess.DEVNULL,
                           stdout=out,stderr=subprocess.STDOUT,timeout=600,check=True)
    if b'UNSPLIT-DEBIAN-INSTALLED' not in (work/'install.log').read_bytes():
        raise RuntimeError('Missing Debian installer completion')
    return work


def verify(work):
    # Boot the installed OS from UEFI without the ISO, injected initrd or kernel.
    # Use a throwaway snapshot so stopping at the login prompt is non-destructive.
    log=work/'first-boot.log'
    with ((work/'system.raw').open('r+b') as disk,(work/'uefi.fd').open('r+b') as nv,
          (work/'system.raw').open('rb') as ro,(work/'uefi.fd').open('rb') as nv_ro,
          log.open('xb') as out):
        fds=tuple(f.fileno() for f in (disk,nv,ro,nv_ro))
        args=console(command(None,saved=fds))+['-snapshot']
        with subprocess.Popen(args,cwd=work,pass_fds=fds,stdin=subprocess.DEVNULL,
                              stdout=out,stderr=subprocess.STDOUT) as proc:
            try:
                for _ in range(150):
                    data=log.read_bytes()
                    if b'Debian GNU/Linux 13' in data and b' login:' in data:
                        print('PASS Debian installer and independent UEFI boot')
                        return
                    if proc.poll() is not None:
                        break
                    time.sleep(1)
                raise RuntimeError('No installed login prompt')
            finally:
                if proc.poll() is None:
                    proc.terminate()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('iso',type=Path)
    parser.add_argument('parent',type=Path)
    parser.add_argument('--guest',type=Path,help='Also rehearse read-only conversion with this trusted copy guest')
    args=parser.parse_args()
    work=install(args.iso,args.parent)
    verify(work)
    if args.guest:
        from import_vm import convert
        convert(work/'system.raw',args.guest,args.parent,vendor_test=True)
