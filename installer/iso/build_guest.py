"""Build the offline deployment guest from a Debian kernel and its matched modules."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def component(path):
    """Track distro inputs, including resolved symlinks and dlopen codecs, outside the guest."""
    record = os.environ.get("UNSPLIT_COMPONENT_RECORD")
    if record:
        with open(record, "a", encoding="utf-8") as log:
            print(Path(path).resolve(strict=True), file=log)


def tools(root, names):
    for name in names:
        tool = shutil.which(name)
        if not tool:
            raise ValueError(name)
        component(tool)
        shutil.copy2(tool, root/'bin'/name)
        if name == 'busybox':
            continue
        libs = subprocess.check_output(['ldd',tool], text=True)
        if 'not found' in libs:
            raise ValueError('Missing shared libraries for ' + name)
        for lib in re.findall(r'(/\S+)\s+\(0x', libs):
            component(lib)
            dest = root/lib[1:]
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(lib, dest)


def binary(root, name, executable):
    shutil.copy2(executable, root/'bin'/name)
    libs = subprocess.check_output(['ldd', executable], text=True)
    if 'not found' in libs:
        raise ValueError('Missing shared libraries for ' + name)
    for lib in re.findall(r'(/\S+)\s+\(0x', libs):
        component(lib)
        target = root/'lib/x86_64-linux-gnu'/Path(lib).name
        if Path(lib).name.startswith('ld-linux'):
            target = root/'lib64'/Path(lib).name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(lib, target)


def restart_tools(root):
    here = Path(__file__).resolve().parent
    args = ['cc', '-O2', '-Wall', '-Wextra', '-Werror']
    subprocess.run([*args, '-static', '-DUNSPLIT_RESTART',
                    here.parents[1]/'diagnostic/trial-hibernation.c',
                    '-o', root/'bin/restart-header'], check=True)
    with tempfile.TemporaryDirectory() as work:
        check = Path(work)/'restart-check'
        subprocess.run([*args, here/'restart-check.c', '-lhivex', '-o', check], check=True)
        binary(root, 'restart-check', check)
    # libhivex uses iconv for both compressed and wide registry key names.
    # glibc loads the converters dynamically, so ldd does not list them.
    codecs = root/'lib/gconv'
    codecs.mkdir()
    for name in ('gconv-modules', 'ISO8859-1.so', 'UTF-16.so'):
        component(Path('/usr/lib/x86_64-linux-gnu/gconv')/name)
        shutil.copy2(Path('/usr/lib/x86_64-linux-gnu/gconv')/name, codecs/name)


def native_template(root):
    here = Path(__file__).resolve().parent
    diag = here.parents[1]/'diagnostic'
    for name in 'bin dev sys proc tmp run newroot modules lib lib64'.split():
        (root/name).mkdir(parents=True, exist_ok=True)
    tools(root, 'busybox blkid blockdev cmp df dumpe2fs e2fsck losetup mount ntfs-3g.probe ntfsinfo resize2fs truncate sha256sum sync umount'.split())
    for tool in ('trial-clock','trial-hibernation'):
        subprocess.run(['cc','-O2','-static',diag/(tool+'.c'),'-o',root/'bin'/tool],check=True)
    shutil.copyfile(here/'native-init',root/'init')
    shutil.copyfile(diag/'capacity-init',root/'capacity')
    shutdown=(diag/'internal-shutdown').read_text()
    for old,new in [('host=/dev/nvme0n1p3','host=$(cat /host-device)'),
                    ('/outer/Unsplit-$token','/outer/UnsplitOS-$token'),
                    ('/mint.ext4','/system.raw')]:
        if shutdown.count(old)!=(2 if old.startswith('/outer/') else 1):
            raise ValueError('Shutdown template changed')
        shutdown=shutdown.replace(old,new)
    # The native profile is always lab=0. Omit the paired test console assertions.
    shutdown=''.join(line for line in shutdown.splitlines(True)
                     if not line.rstrip().endswith(' # lab-only'))
    (root/'shutdown').write_text(shutdown.replace('Mint','Linux'))
    for f in [root/'init',root/'shutdown']:
        f.chmod(0o755)
        subprocess.run(['sh','-n',f],check=True)
    if __package__:
        from . import fedora
    else:
        import fedora
    def once(text, old, new):
        if text.count(old)!=1:
            raise ValueError('Unexpected checker template')
        return text.replace(old,new)
    security=root.parent/'security'
    (security/'bin').mkdir(parents=True)
    shutil.copy2(root/'shutdown',security/'shutdown')
    fedora.install(security,once,native=True)


def copy_modules(root, release, names):
    modules = {}
    for name in names:
        deps = subprocess.check_output(['modprobe','-S',release,'--show-depends',name],text=True)
        for line in deps.splitlines():
            if not line.startswith('insmod '):
                continue
            path = Path(line.split()[1])
            dest = root/'modules'/(path.name.split('.ko')[0]+'.ko')
            if dest in modules:
                continue
            modules[dest] = True
            component(path)
            if path.suffix == '.ko':
                shutil.copyfile(path, dest)
            else:
                with dest.open('wb') as f:
                    subprocess.run(['zstd' if path.suffix=='.zst' else 'xz','-dc',path],stdout=f,check=True)
    (root/'load').write_text(''.join('/modules/'+i.name+'\n' for i in modules))


def build(out, kernel, local_rtc_zone=None, *, native=False, protected=False, restart_trial=False):
    if restart_trial and (not native or protected):
        raise ValueError('Use the restart trial only with the standalone native guest')
    if protected and not native:
        raise ValueError('Protected boot requires native conversion')
    if local_rtc_zone is not None and not re.fullmatch(
            r'[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+){0,3}',local_rtc_zone):
        raise ValueError('Expected a zoneinfo name for the trial clock')
    out.mkdir(mode=0o700)
    release = kernel.name.removeprefix('vmlinuz-')
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        for name in ['bin', 'dev', 'proc', 'sys', 'tmp', 'media', 'modules', 'target', 'base', 'layers', 'etc']:
            (root/name).mkdir()
        tools(root, 'busybox rsync mke2fs e2fsck modprobe blkid mount umount sed cp'.split())
        if native:
            tools(root, 'cpio gzip xz zstd sort'.split())
            native_template(root/'native')
            if restart_trial:
                restart_tools(root/'native')
                (root/'native/restart-only').touch()
            if protected:
                (root/'protected-drivers').touch()
            shutil.copyfile(Path(__file__).with_name('prepare-native'),root/'prepare-native')
            shutil.copyfile(Path(__file__).with_name('discover-root'),root/'discover-root')
        component('/etc/mke2fs.conf')
        shutil.copy2('/etc/mke2fs.conf',root/'etc')
        names = ('virtio_blk', 'sr_mod', 'ahci', 'loop', 'ext4', 'isofs', 'squashfs',
                 'overlay', 'erofs', 'virtio_console') + (('btrfs','xfs','vfat','nls_cp437','nls_iso8859-1') if native else ())
        copy_modules(root, release, names)
        shutil.copyfile(Path(__file__).with_name('deploy-init'),root/'init')
        if not native:
            for name in ('import-root', 'prepare-lab', 'discover-lab'):
                shutil.copyfile(Path(__file__).with_name(name), root/name)
                subprocess.run(['sh','-n',root/name],check=True)
        subprocess.run(['sh','-n',root/'init'],check=True)
        if local_rtc_zone is not None:
            (root/'local-rtc-zone').write_text(local_rtc_zone+'\n')
        (root/'init').chmod(0o755)
        with (out/'initrd').open('xb') as f:
            subprocess.run(['bash','-eo','pipefail','-c',
                            'find . -print0 | sort -z | cpio --quiet --null --owner=0:0 -o -H newc | gzip -1'],
                           cwd=root, check=True, stdout=f)
        component(kernel)
        shutil.copyfile(kernel,out/'vmlinuz')
    (out/'SHA256SUMS').write_text(''.join(hashlib.sha256((out/n).read_bytes()).hexdigest()+'  '+n+'\n'
                                       for n in ('initrd','vmlinuz')))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('kernel',type=Path)
    parser.add_argument('--local-rtc-zone',help='Zoneinfo name for a confirmed local-time RTC on a live-media trial PC')
    parser.add_argument('--native',action='store_true',help='Include the generic systemd conversion path')
    parser.add_argument('--protected',action='store_true',help='Include the protected boot lab drivers with --native')
    parser.add_argument('--restart-trial',action='store_true',help='Require a one-use Windows restart for every boot')
    args=parser.parse_args()
    if args.protected and not args.native:
        parser.error('--protected requires --native')
    build(args.out,args.kernel,args.local_rtc_zone,native=args.native,protected=args.protected,
          restart_trial=args.restart_trial)
