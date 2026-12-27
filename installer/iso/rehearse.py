"""Rehearse native driver loading against a blank emulated NVMe, without a real disk."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def rehearse(uki):
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        subprocess.run(['objcopy','--dump-section','.initrd=initrd','--dump-section','.linux=kernel',
                        '--dump-section','.cmdline=cmdline',uki.resolve(),'copy.efi'],cwd=root,check=True)
        # The real init must get past the drivers but fail its disk fingerprint check.
        # A partition 3 is needed for polling, three partitions must fail the six-part check.
        with (root/'empty.raw').open('xb') as f:
            f.truncate(128*1024**2)
        subprocess.run(['sfdisk','empty.raw'],input=b'label: gpt\n,16M\n,16M\n,64M\n',cwd=root,
                       check=True,stdout=subprocess.DEVNULL)
        cmd=(root/'cmdline').read_text().rstrip(chr(0)).replace('console=tty0','console=ttyS0')
        args=['qemu-system-x86_64','-no-user-config','-nodefaults','-no-reboot',
              '-machine','q35,accel=kvm','-cpu','host','-smp','2','-m','1536',
              '-nic','none','-display','none','-serial','stdio',
              '-smbios','type=1,product=ROG Zephyrus M16 GU604VI',
              '-bios','/usr/share/ovmf/OVMF.fd',
              '-drive','file=empty.raw,format=raw,readonly=on,if=none,id=host',
              '-device','nvme,serial=SIMULATOR,drive=host',
              '-kernel','kernel','-initrd','initrd','-append',cmd]
        import shutil
        if not Path(args[args.index('-bios')+1]).is_file():
            i=args.index('-bios')
            shutil.copyfile('/usr/share/OVMF/OVMF_VARS_4M.fd',root/'vars.fd')
            args[i:i+2]=['-drive','if=pflash,format=raw,unit=0,file=/usr/share/OVMF/OVMF_CODE_4M.fd,readonly=on',
                         '-drive','if=pflash,format=raw,unit=1,file=vars.fd']
        with (root/'console.log').open('wb') as log:
            with subprocess.Popen(args,cwd=root,stdout=log,stderr=subprocess.STDOUT) as proc:
                try:
                    for _ in range(250):
                        data=(root/'console.log').read_bytes()
                        if b'Expected the reclaimed disk.' in data:
                            return
                        if proc.poll() is not None or b'STOP 09' in data:
                            break
                        import time
                        time.sleep(.1)
                    raise RuntimeError(data[-1000:])
                finally:
                    if proc.poll() is None:
                        proc.kill()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files',type=Path,nargs='+')
    for image in parser.parse_args().files:
        rehearse(image)
        print('Loaded storage drivers and refused a foreign layout',image)
