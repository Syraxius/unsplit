"""Install onto a fresh disk and prepare read-only sources for native boot."""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

GIB = 1024**3
RESERVE = 42 * GIB
OVMF = Path('/usr/share/OVMF')
QEMU = '/usr/bin/qemu-system-x86_64'


def digest(file):
    file.seek(0)
    h = hashlib.sha256()
    while chunk := file.read(4*1024**2):
        h.update(chunk)
    file.seek(0)
    return h.hexdigest()


def validate(file, expected):
    s = os.fstat(file.fileno())
    if not stat.S_ISREG(s.st_mode) or not 1024**2 <= s.st_size <= 16*GIB:
        raise ValueError('Choose a regular ISO file between 1 MiB and 16 GiB.')
    if not re.fullmatch('[0-9a-f]{64}',expected) or digest(file) != expected:
        raise ValueError('The image does not match the supplied SHA-256.')
    if os.fstat(file.fileno()).st_mtime_ns != s.st_mtime_ns:
        raise ValueError('The ISO changed during verification.')


def target(directory, size):
    if not 16 <= size <= 128:
        raise ValueError('Choose between 16 and 128 GiB.')
    space = shutil.disk_usage(directory).free
    if space < RESERVE + (size+1)*GIB:
        raise ValueError(f'Free {(RESERVE+(size+1)*GIB-space+GIB-1)//GIB} more GiB before installation.')
    path = directory/'system.raw'
    with path.open('xb') as disk:
        disk.truncate(size*GIB)
        if os.fstat(disk.fileno()).st_blocks*512 < size*GIB:
            os.posix_fallocate(disk.fileno(),0,size*GIB)
        os.fsync(disk.fileno())
        meta = os.fstat(disk.fileno())
        if meta.st_size != size*GIB or meta.st_blocks*512 < size*GIB:
            raise OSError('The target could not be fully reserved.')


def command(fd, *, deploy=False, graphical=True, saved=None, import_disk=False):
    args = [QEMU,'-no-user-config','-nodefaults','-no-reboot',
            '-machine','q35,accel=kvm','-cpu','host','-smp','4','-m','4096',
            '-sandbox','on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny',
            '-nic','none','-monitor','none','-parallel','none',
            '-smbios','type=1,product=UnsplitInstallerVM']
    disk, variables='system.raw','uefi.fd'
    if import_disk:
        if not deploy or saved is not None or fd is None:
            raise ValueError('Disk copy requires the standalone conversion guest.')
    elif saved is None:
        args += ['-add-fd',f'fd={fd},set=1',
                 '-drive','if=none,id=opt,file=/dev/fdset/1,media=cdrom,format=raw,readonly=on',
                 '-device','ide-cd,drive=opt,bootindex=1']
    else:
        if fd is not None or deploy:
            raise ValueError('A saved disk cannot be used as an installation target.')
        disk, variables='/dev/fdset/2','/dev/fdset/3'
        for fd, group in zip(saved,(2,3,2,3),strict=True):
            args += ['-add-fd',f'fd={fd},set={group}']
    args += ['-drive',f'if=none,id=target,file={disk},format=raw,discard=ignore',
             '-device','virtio-blk-pci,drive=target,serial=UNSPLIT-NEW,bootindex=2']
    if deploy:
        if import_disk:
            args += ['-add-fd',f'fd={fd},set=1',
                     '-drive','if=none,id=source,file=/dev/fdset/1,format=raw,readonly=on',
                     '-device','virtio-blk-pci,drive=source,serial=UNSPLIT-SOURCE']
        args += ['-display','none','-serial','stdio','-kernel','vmlinuz','-initrd','initrd',
                 '-append','console=ttyS0 quiet rdinit=/init panic=5 unsplit.deploy=1']
        if import_disk:
            args[-1]+=' unsplit.import=1'
    else:
        args += ['-name','Unsplit - Linux setup' if saved else 'Unsplit - Linux installer',
                 '-drive',f'if=pflash,unit=0,format=raw,file={OVMF}/OVMF_CODE_4M.fd,readonly=on',
                 '-drive',f'if=pflash,unit=1,format=raw,file={variables}','-device','VGA',
                 '-device','qemu-xhci','-device','usb-tablet','-serial','none',
                 '-display','gtk,gl=off,zoom-to-fit=on' if graphical else 'none']
        if not graphical:
            args += ['-qmp','unix:qmp.sock,server=on,wait=off']
    return args


def kvm_check():
    if os.geteuid() == 0:
        raise ValueError('Run the installer as an ordinary user.')
    with open('/dev/kvm','rb+',buffering=0) as k:
        if fcntl.ioctl(k,0xae00) != 12:
            raise OSError('KVM unavailable')
        os.close(fcntl.ioctl(k,0xae01,0))

def preflight():
    kvm_check()
    if not os.access(QEMU,os.X_OK):
        raise FileNotFoundError('Install qemu-system-x86 in the WSL environment.')


def install(iso, expected, parent, size, setup, run, display):
    preflight()
    if not parent.is_dir() or parent.is_symlink():
        raise ValueError('Invalid output directory.')
    with os.fdopen(os.open(iso,os.O_NOFOLLOW|os.O_RDONLY|os.O_NONBLOCK),'rb') as media:
        validate(media,expected)
        directory = Path(tempfile.mkdtemp(prefix='vm-',dir=parent)).resolve()
        try:
            setup(directory)
            target(directory,size)
        except (ValueError,OSError):
            shutil.rmtree(directory)
            raise
        result = dict(iso=iso.name,sha256=expected,capacity_gib=size,mode='isolated')
        if display:
            result['display']=re.sub(r'[^a-zA-Z0-9 ._+-]', '_', display)[:55].strip()
        run(directory,media.fileno(),result)
        with (directory/'receipt.json').open('x') as f:
            json.dump(result,f)
        return directory


def run_installer(directory,fd,result):
    # The distribution owns the setup window. Do not keep a transcript.
    proc=subprocess.run(command(fd),cwd=directory,stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(fd,))
    if proc.returncode:
        raise RuntimeError('The installer closed unexpectedly. Check the ISO and try again.')


def setup_firmware(directory):
    shutil.copyfile(OVMF/'OVMF_VARS_4M.fd',directory/'uefi.fd')


def graphical_preflight():
    # X/Wayland sockets may still exist in an SSH or disconnected WSLg session.
    # Check the actual display before spending space on the ISO and virtual disk.
    probe = 'import ctypes as c; raise SystemExit(not c.CDLL("libgtk-3.so.0").gtk_init_check(None,None))'
    try:
        if subprocess.run([sys.executable,'-IB','-c',probe],timeout=12,
                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode==0:
            return
    except subprocess.TimeoutExpired:
        pass
    raise ValueError('No working WSLg display. Start from the signed-in Windows desktop with qemu-system-gui installed.')


def kvm_status():
    if os.geteuid() == 0:
        return 'root'
    try:
        kvm_check()
    except PermissionError:
        return 'denied'
    except (OSError, ValueError):
        return 'missing'
    return 'ok'


def probe():
    """No ISO, guest, root shell or persistent access change is needed."""
    if os.geteuid() == 0:
        return 'root 0 0 0 -1'
    try:
        graphical_preflight()
        gui = True
    except (ValueError, OSError):
        gui = False
    try:
        help_text = subprocess.run([QEMU, '-display', 'help'], stdin=subprocess.DEVNULL,
            capture_output=True, timeout=5, check=True).stdout
        qemu = b'gtk' in help_text.split()
    except (OSError, subprocess.SubprocessError):
        qemu = False
    firmware = all((OVMF/n).is_file() and os.access(OVMF/n,os.R_OK)
                   for n in ('OVMF_CODE_4M.fd','OVMF_VARS_4M.fd'))
    try:
        free = min(shutil.disk_usage(p).free for p in ('/mnt/c',Path.home()))
    except OSError:
        free = -1
    return f'{kvm_status()} {int(qemu)} {int(gui)} {int(firmware)} {free}'


def windows(encoded, expected, size):
    # Never mount a Windows volume inside the VM. Make a private, immutable
    # copy so the installer cannot race with later edits to the Windows ISO.
    preflight()
    if not re.fullmatch('[0-9a-f]{64}',expected) or not 16 <= size <= 128:
        raise ValueError('Invalid checksum or disk size.')
    win=base64.b64decode(encoded,validate=True).decode('utf-8')
    if (not re.fullmatch(r'[cC]:\\[^:/]+[.]iso',win,re.I)
            or any(part in ('','.','..') for part in win[3:].split(chr(92)))):
        raise ValueError('Use a local ISO on C:.')
    path=Path('/mnt/c').joinpath(*win[3:].split(chr(92)))
    graphical_preflight()
    parent=Path.home()/'Unsplit'
    parent.mkdir(mode=0o700,exist_ok=True)
    if parent.is_symlink() or parent.stat().st_uid!=os.getuid() or parent.stat().st_mode&0o077:
        raise ValueError('The Ubuntu Unsplit directory must be private.')
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as src:
        st=os.fstat(src.fileno())
        if not stat.S_ISREG(st.st_mode) or not 1024**2 <= st.st_size <= 16*GIB:
            raise ValueError('Invalid ISO size or file type.')
        need=(size+2)*GIB+st.st_size+RESERVE
        if not 16<=size<=128 or min(shutil.disk_usage(p).free for p in ('/mnt/c',parent))<need:
            raise ValueError('Insufficient reserved space.')
        with tempfile.TemporaryDirectory(dir=parent) as temp:
            iso=Path(temp)/'optical.iso'
            with iso.open('xb') as dst:
                left=st.st_size
                while left:
                    data=src.read(min(4*1024**2,left))
                    if not data:
                        raise ValueError('ISO changed during copy.')
                    dst.write(data)
                    left-=len(data)
            iso.chmod(0o400)
            return install(iso,expected,parent,size,setup_firmware,run_installer,path.stem)


def saved_file(parent, name, writable=False):
    flags=os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_RDWR if writable else os.O_RDONLY)
    file=os.fdopen(os.open(name,flags,dir_fd=parent),'r+b' if writable else 'rb')
    info=os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.getuid():
        file.close()
        raise ValueError('Unrecognized installation file.')
    return file


# Only the packaged conversion launcher supplies a guest. It never takes
# a kernel or initrd path from an installed system or ISO.
COPY_GUEST = None


# Native builds convert the installed disk, never extract a supplied ISO on
# the host. Only opaque, length-limited blobs cross the VM boundary.
TAIL=192*1024**2


def split_native(work, size, source_hash):
    cap=size*GIB
    with (work/'system.raw').open('r+b') as disk:
        if os.fstat(disk.fileno()).st_size!=cap+TAIL:
            raise ValueError('Wrong target capacity')
        disk.seek(cap)
        match=re.fullmatch(rb'UNSPLIT1 ([0-9]{1,9}) ([0-9]{1,9}) ([a-f0-9-]{36}) '
                          rb'([0-9][A-Za-z0-9._+-]{2,95}) ([A-Za-z0-9][A-Za-z0-9 ._()+-]{0,55})\n',
                          disk.readline(256))
        if not match:
            raise ValueError('Missing kernel or boot image')
        k,r,ident,release,title=[v.decode('ascii') for v in match.groups()]
        if str(uuid.UUID(ident))!=ident or not (1024**2 <= int(k)<63*1024**2 and 1024**2 <= int(r)<128*1024**2):
            raise ValueError('Invalid boot files')
        log=(work/'console.log').read_bytes().replace(b'\r',b'').splitlines()
        if (log.count(('UNSPLIT-CLOSED '+ident).encode())!=1 or
                log.count(('UNSPLIT-NATIVE-EXPORT '+ident+' '+release).encode())!=1 or
                any(line.startswith(b'UNSPLIT-FAIL') for line in log)):
            raise ValueError('The offline check did not complete.')
        for off,amount,name in [(1,int(k),'kernel'),(64,int(r),'ramdisk')]:
            disk.seek(cap+off*1024**2)
            data=disk.read(amount)
            if len(data)!=amount or (name=='kernel' and data[514:518]!=b'HdrS') or (
                    name=='ramdisk' and not data.startswith(b'\x1f\x8b')):
                raise ValueError('Expected a Linux x86 kernel and gzip initramfs')
            with (work/name).open('xb') as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
        disk.truncate(cap)
        os.fsync(disk.fileno())
    return [ident,release,title.strip(),str(size),source_hash]


def verify_native(work, fields):
    # Exercise the exported kernel against the actual image as an emulated
    # NVMe. No boot variables, second disk, writable drive or host network.
    args=[QEMU,'-no-user-config','-nodefaults','-no-reboot',
          '-machine','q35,accel=kvm','-cpu','host','-smp','2','-m','2048',
          '-sandbox','on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny',
          '-nic','none','-monitor','none','-display','none','-serial','stdio',
          '-smbios','type=1,product=UnsplitVerify',
          '-drive','if=none,id=os,file=system.raw,format=raw,readonly=on',
          '-device','nvme,drive=os,serial=UOS-VERIFY',
          '-kernel','kernel','-initrd','ramdisk','-append',
          'console=ttyS0 quiet panic=5 rdinit=/init unsplit.verify=1']
    with (work/'verify.log').open('xb') as out:
        subprocess.run(args,cwd=work,stdin=subprocess.DEVNULL,stdout=out,
                       stderr=subprocess.STDOUT,timeout=240,check=True)
    lines=(work/'verify.log').read_bytes().splitlines()
    if lines.count(('UNSPLIT-VERIFIED '+fields[0]+' '+fields[1]).encode())!=1 or any(
            l.startswith(b'UNSPLIT-STOP') for l in lines):
        raise ValueError('The installed kernel could not boot the copy with NVMe, NTFS3, loop and ext4.')
    for name in ('kernel','ramdisk','system.raw'):
        with (work/name).open('rb') as f:
            fields.append(digest(f))
    data=('\n'.join(['unsplit-native-1']+fields)+'\n').encode('ascii')
    with (work/'manifest').open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return hashlib.sha256(data).hexdigest()


def convert_native(src, work, source_hash, guest=None, *, partition_gib=None):
    info=os.fstat(src.fileno())
    size=info.st_size//GIB if partition_gib is None else partition_gib
    if ((partition_gib is None and size*GIB!=info.st_size) or not 16<=size<=128 or not re.fullmatch('[0-9a-f]{64}',source_hash)
            or work.is_symlink() or any(work.iterdir())):
        raise ValueError('A new private staging directory and a known installation are required.')
    if shutil.disk_usage(work).free < RESERVE+(size*2+1)*GIB:
        raise ValueError(f'Allow {43+2*size} GiB for conversion, publication and the Windows reserve.')
    for name in ('vmlinuz','initrd'):
        with (work/name).open('xb') as out:
            out.write((guest/name).read_bytes() if guest else base64.b64decode(COPY_GUEST[name],validate=True))
    with (work/'system.raw').open('xb') as disk:
        disk.truncate(size*GIB+TAIL)
    args=command(src.fileno(),deploy=True,import_disk=True)
    args[-1]+=' unsplit.native=1'
    if partition_gib is not None:
        args[-1]+=' unsplit.partition=1'
    with (work/'console.log').open('xb') as out:
        subprocess.run(args,pass_fds=(src.fileno(),),cwd=work,stdin=subprocess.DEVNULL,
                       stdout=out,stderr=subprocess.STDOUT,timeout=3600,check=True)
    if os.fstat(src.fileno()).st_mtime_ns!=info.st_mtime_ns:
        raise ValueError('The original disk changed during conversion.')
    failures=re.findall(rb'^UNSPLIT-FAIL ([a-z-]+)\r?$',(work/'console.log').read_bytes(),re.M)
    if failures:
        raise ValueError('Conversion stopped at '+failures[-1].decode()+'. Check the Linux layout, filesystem and kernel. The original installation is intact.')
    fields=split_native(work,size,source_hash)
    return verify_native(work,fields)


def stage_path(encoded):
    path=base64.b64decode(encoded,validate=True).decode('utf-8')
    parts=path.split(chr(92))
    if (len(parts)<3 or parts[0].lower()!='c:' or
            any(p in ('','.','..') or ':' in p or '/' in p for p in parts[1:]) or
            not re.fullmatch('UnsplitStage-[a-f0-9]{32}',parts[-1])):
        raise ValueError('Invalid staging folder.')
    dest=Path('/mnt/c').joinpath(*parts[1:])
    if not dest.is_dir() or dest.resolve(strict=True)!=dest:
        raise ValueError('Staging cannot use symbolic links.')
    return dest


def stage_native(src, parent, dest, source_hash, *, partition_gib=None):
    # Direct random block I/O on a DrvFs target can stall QEMU. Run both
    # guests entirely in WSL, then stream the verified files out sequentially.
    size=os.fstat(src.fileno()).st_size
    minimum=RESERVE+2*(partition_gib*GIB if partition_gib else size)+GIB
    def check_space():
        if shutil.disk_usage(dest).free < minimum:
            raise ValueError(f'Allow {minimum//GIB} GiB free on C: for staging, installation and the Windows reserve.')
    if dest.is_symlink() or any(dest.iterdir()):
        raise ValueError('Use a new empty staging folder.')
    check_space()
    with tempfile.TemporaryDirectory(prefix='convert-',dir=parent) as temp:
        work=Path(temp)
        result=convert_native(src,work,source_hash,**({"partition_gib":partition_gib} if partition_gib else {}))
        check_space()
        # Publish the manifest last. Windows checks the digest and verifies
        # its own copy of every component before adding a menu entry.
        for name in ('kernel','ramdisk','system.raw','manifest'):
            with (work/name).open('rb') as f, (dest/name).open('xb') as out:
                shutil.copyfileobj(f,out,length=4*1024**2)
                out.flush()
                os.fsync(out.fileno())
        return result


def stage_partition(token, dest, expected, size):
    """Stream only the ACL-protected Windows snapshot into private scratch space."""
    if not re.fullmatch('[a-f0-9]{32}',token) or not re.fullmatch('[a-f0-9]{64}',expected) or not 16<=size<=128:
        raise ValueError('Invalid migration request.')
    preflight()
    src=Path('/mnt/c')/('UnsplitImport-'+token)/'system.raw'
    if src.resolve(strict=True)!=src:
        raise ValueError('Unexpected migration path.')
    parent=Path.home()/'Unsplit'
    parent.mkdir(mode=0o700,exist_ok=True)
    if parent.is_symlink() or parent.stat().st_uid!=os.getuid() or parent.stat().st_mode&0o077:
        raise ValueError('Use your private Unsplit directory.')
    with os.fdopen(os.open(src,os.O_NOFOLLOW|os.O_RDONLY|os.O_NONBLOCK),'rb') as source:
        info=os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size<4096 or info.st_size%512 or info.st_size>4096*GIB:
            raise ValueError('Invalid source length.')
        minimum=RESERVE+info.st_size+(3*size+2)*GIB
        if min(shutil.disk_usage(p).free for p in (parent,dest))<minimum:
            raise ValueError(f'Allow {(minimum+GIB-1)//GIB} GiB of working space on Windows and in Ubuntu.')
        with tempfile.TemporaryFile(dir=parent) as scratch:
            shutil.copyfileobj(source,scratch,length=4*1024**2)
            scratch.flush()
            if scratch.tell()!=info.st_size or digest(scratch)!=expected:
                raise ValueError('Migration snapshot changed. Start a fresh copy.')
            # Give the converter a read-only descriptor even for the scratch file.
            with open('/proc/self/fd/'+str(scratch.fileno()),'rb') as disk:
                return stage_native(disk,parent,dest,expected,partition_gib=size)


def setup_identity(folder):
    """Bind automatic cleanup to the exact unchanged files used during conversion."""
    entries=[]
    for name in sorted(os.listdir(folder)):
        if name not in ('system.raw','uefi.fd','console.log','receipt.json'):
            raise ValueError('Unexpected installation files.')
        with saved_file(folder,name) as f:
            st=os.fstat(f.fileno())
            entries.append((name,st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns))
    return hashlib.sha256(repr(entries).encode('ascii')).hexdigest()


def delete_source(name, expected, identity=None):
    """Only remove a private, inactive installation with the reviewed receipt."""
    if not re.fullmatch('vm-[a-z0-9_]{8}',name) or not re.fullmatch('[0-9a-f]{64}',expected):
        raise ValueError('Invalid installation ID.')
    flags=os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY
    root=os.open(Path.home()/'Unsplit',flags)
    try:
        folder=os.open(name,flags,dir_fd=root)
        try:
            for fd in (root,folder):
                meta=os.fstat(fd)
                if meta.st_uid!=os.getuid() or meta.st_mode&0o077:
                    raise ValueError('Check ownership of the installation folder.')
            with saved_file(folder,'system.raw') as disk, saved_file(folder,'receipt.json') as source:
                fcntl.flock(disk,fcntl.LOCK_EX|fcntl.LOCK_NB)
                raw=source.read(1025)
                record=json.loads(raw)
                validate_record(record)
                names=['system.raw','uefi.fd','receipt.json']
                # Older versions saved a console log alongside the setup disk.
                if 'console.log' in os.listdir(folder):
                    names.append('console.log')
                if identity is not None and identity!=setup_identity(folder):
                    raise ValueError('Setup files changed. Files kept.')
                if (len(raw)>1024 or hashlib.sha256(raw).hexdigest()!=expected
                        or os.fstat(disk.fileno()).st_size!=record['capacity_gib']*GIB
                        or set(os.listdir(folder))!=set(names)):
                    raise ValueError('Installation changed. Refresh Installed OSes.')
                for n in names:
                    with saved_file(folder,n):
                        pass
                if not os.path.samestat(os.fstat(folder),os.stat(name,dir_fd=root,follow_symlinks=False)):
                    raise ValueError('Installation folder changed.')
                for n in names:
                    os.unlink(n,dir_fd=folder)
                os.rmdir(name,dir_fd=root)
        finally:
            os.close(folder)
    finally:
        os.close(root)
    return name


def validate_record(record):
    if (not isinstance(record,dict) or record.get('mode')!='isolated'
            or record.get('iso')!='optical.iso' or not re.fullmatch('[0-9a-f]{64}',str(record.get('sha256')))
            or type(record.get('capacity_gib'))!=int or not 16<=record['capacity_gib']<=128):
        raise ValueError('This is not an installation from the Windows installer.')


def list_vms(with_digest=False):
    """List private receipts only. Preparation rechecks the selected installation."""
    parent=Path.home()/'Unsplit'
    try:
        root=os.open(parent, os.O_NOFOLLOW | os.O_DIRECTORY | os.O_RDONLY)
    except FileNotFoundError:
        return []
    try:
        def private(fd):
            st=os.fstat(fd)
            return st.st_uid==os.getuid() and not st.st_mode & 0o077
        if not private(root):
            raise ValueError('Use only your own private installation directory.')
        rows=[]
        for name in sorted(os.listdir(root)):
            if not re.fullmatch('vm-[a-z0-9_]{8}',name):
                continue
            try:
                fd=os.open(name,os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY,dir_fd=root)
                try:
                    if not private(fd):
                        continue
                    with saved_file(fd,'receipt.json') as file:
                        raw=file.read(1025)
                        if len(raw)>1024: continue
                        record=json.loads(raw)
                    validate_record(record)
                    label=record.get('display')
                    if not isinstance(label,str) or not re.fullmatch('[a-zA-Z0-9 ._+-]{1,55}',label):
                        label='Linux'
                    rows.append(f"{name}\t{record['capacity_gib']}\t{label.strip() or 'Linux'}")
                    if with_digest:
                        rows[-1]=rows[-1]+'\t'+hashlib.sha256(raw).hexdigest()
                    if len(rows)==256:
                        break
                finally:
                    os.close(fd)
            except (ValueError,OSError,RecursionError):
                continue
        return rows
    finally:
        os.close(root)


def prepare_installation(name, native, expected, converter=None):
    if not re.fullmatch('vm-[a-z0-9_]{8}',name):
        raise ValueError('Enter just the installation ID.')
    if native is None and converter is None:
        raise ValueError('Installed systems can only boot natively.')
    preflight()
    if COPY_GUEST is None:
        raise ValueError('No trusted copy guest in this build.')
    parent=Path.home()/'Unsplit'
    if parent.is_symlink() or min(shutil.disk_usage(p).free for p in ('/mnt/c',parent)) < RESERVE+(22 if native is None else 1)*GIB:
        raise ValueError('Check the installation folder and free space before starting.')
    for path in (parent,parent/name):
        info=path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077:
            raise ValueError('Use only your own private installation directory.')
    folder=os.open(parent/name,os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        with saved_file(folder,'receipt.json') as source:
            receipt=source.read(1025)
            if len(receipt)>1024 or (native is not None and hashlib.sha256(receipt).hexdigest()!=expected):
                raise ValueError('Installation changed. Refresh Installed OSes.')
            record=json.loads(receipt)
        validate_record(record)
        with saved_file(folder,'system.raw') as disk, saved_file(folder,'uefi.fd') as nv:
            info=os.fstat(disk.fileno())
            if (info.st_size!=record['capacity_gib']*GIB or info.st_blocks*512<info.st_size
                    or os.fstat(nv.fileno()).st_size!=(OVMF/'OVMF_VARS_4M.fd').stat().st_size):
                raise ValueError('Unexpected installation disk or firmware size.')
            fcntl.flock(disk,fcntl.LOCK_EX | fcntl.LOCK_NB)
            if native is not None:
                identity=setup_identity(folder)
                manifest=stage_native(disk,parent,native,record['sha256'])
                if not manifest or setup_identity(folder)!=identity:
                    raise ValueError('The installation changed during preparation.')
                return manifest+' '+identity
            return converter(disk,parent)
    finally:
        os.close(folder)


def windows_main(args):
    """Machine-readable replies only. Never relay raw exceptions to the Windows UI."""
    try:
        if args == ['--probe']:
            print(probe())
        elif args == ['--kvm']:
            print(kvm_status())
        elif args == ['--inventory']:
            print('\n'.join(list_vms(with_digest=True)))
        elif len(args) == 4 and args[0] == '--native':
            print(prepare_installation(args[1],stage_path(args[2]),args[3]))
        elif len(args) == 4 and args[0] == '--finish':
            print(delete_source(args[1],args[2],args[3]))
        elif len(args) == 3 and args[0] == '--delete':
            print(delete_source(args[1],args[2]))
        elif len(args) == 5 and args[0] == '--partition':
            print(stage_partition(args[1],stage_path(args[2]),args[3],int(args[4])))
        elif len(args) == 4 and args[0] == '--windows':
            print(windows(args[1],args[2],int(args[3])).name)
        else:
            raise ValueError('Invalid installation request.')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        if isinstance(exc, OSError) and exc.errno == 28:
            message = 'Free space on Windows and in Ubuntu, then try again.'
        elif isinstance(exc, subprocess.TimeoutExpired):
            message = 'The operation timed out. Check the Linux installation before trying again.'
        elif type(exc) in (ValueError, RuntimeError) and re.fullmatch(r"[A-Z][a-zA-Z0-9 ,.:()_-]{1,300}", str(exc)):
            message = str(exc)
        else:
            message = 'The operation failed. Check Ubuntu on WSL 2 and the available disk space.'
        sys.exit('Unsplit: ' + message)


# Standalone qualification CLI. Excluded from both Windows resources.
def launch(iso, expected, parent, size, guest=None, smoke=None, display=None):
    preflight()
    if guest and (smoke or size != 20):
        raise ValueError('The qualification guest requires a 20 GiB target.')
    if guest:
        pins = json.loads(Path(__file__).with_name('catalog.json').read_text())
        if pins.get(iso.name)!=expected:
            raise ValueError('Automatic deployment requires a paired distribution ISO.')
    def setup(directory):
        if sys.argv[1:2] != ["--windows"]:
            print(directory,flush=True)
        if guest:
            for name in ('vmlinuz','initrd'):
                shutil.copyfile(guest/name,directory/name)
        else:
            shutil.copyfile(OVMF/'OVMF_VARS_4M.fd',directory/'uefi.fd')
    def run(directory,fd,result):
        args = command(fd,deploy=bool(guest),graphical=not smoke)
        with (directory/'console.log').open('xb') as log:
            with subprocess.Popen(args,cwd=directory,stdin=subprocess.DEVNULL,
                                  stdout=log,stderr=subprocess.STDOUT,pass_fds=(fd,)) as proc:
                try:
                    if smoke:
                        smoke(directory,proc)
                    if proc.wait(timeout=1800 if guest else None)!=0:
                        raise RuntimeError('The installer closed unexpectedly. Check the ISO and try again.')
                finally:
                    if proc.poll() is None:
                        proc.kill()
        if guest:
            lines = (directory/'console.log').read_text(errors='replace')
            found = re.findall(r'^UNSPLIT-CLOSED ([0-9a-f-]{36})\r?$',lines,re.M)
            if len(found)!=1 or 'UNSPLIT-FAIL' in lines or 'UNSPLIT-DEVICES' not in lines:
                raise RuntimeError('Guest did not verify the installation.')
            result.update(mode='offline-qualification',uuid=str(uuid.UUID(found[0])))
    return install(iso,expected,parent,size,setup,run,display)


def convert_open(src, parent, guest=None, *, vendor_test=False):
    info=os.fstat(src.fileno())
    work=Path(tempfile.mkdtemp(prefix='vm-',dir=parent)).resolve()
    try:
        for name in ('vmlinuz','initrd'):
            if guest is not None:
                shutil.copyfile(guest/name,work/name)
            else:
                with (work/name).open('xb') as output:
                    output.write(base64.b64decode(COPY_GUEST[name],validate=True))
        target(work,20)
        with (work/'console.log').open('xb') as out:
            subprocess.run(command(src.fileno(),deploy=True,import_disk=True),
                           pass_fds=(src.fileno(),),cwd=work,stdin=subprocess.DEVNULL,
                           stdout=out,stderr=subprocess.STDOUT,check=True,timeout=900)
        if os.fstat(src.fileno()).st_mtime_ns != info.st_mtime_ns:
            raise ValueError('The original disk changed during the copy.')
        log=(work/'console.log').read_bytes()
        closed=re.findall(rb'^UNSPLIT-CLOSED ([a-f0-9-]{36})\r?$',log,re.M)
        if len(closed)!=1 or b'UNSPLIT-FAIL' in log or b'UNSPLIT-IMPORT one checked ext4 root' not in log:
            raise ValueError('Copy refused. Use a clean GPT disk with an EFI partition, one ext4 root, optional swap, and a system that fits in 20 GiB.')
        receipt=dict(mode='vm-copy-only',uuid=str(uuid.UUID(closed[0].decode())),capacity_gib=20)
        if vendor_test:
            from debian_trial import SHA256
            receipt.update(mode='installed-vm-rehearsal',iso='debian-13.8.0-amd64-netinst.iso',sha256=SHA256)
        with (work/'receipt.json').open('x') as out:
            json.dump(receipt,out)
        for item in ('vmlinuz','initrd'):
            (work/item).unlink()
        return work
    except BaseException:
        # Only this newly allocated copy is disposable. The source stays read-only.
        shutil.rmtree(work)
        raise


def resume(name, *, prepare=False, native=None, expected=None):
    return prepare_installation(name,native,expected,convert_open if prepare else None)


if __name__=='__main__':
    if sys.argv[1:2] == ['--list']:
        print('\n'.join(list_vms()))
        sys.exit(0)
    if len(sys.argv)==3 and sys.argv[1]=='--copy':
        print(resume(sys.argv[2],prepare=True).name)
        sys.exit(0)
    if sys.argv[1:2] and sys.argv[1].startswith('--') and sys.argv[1]!='--help':
        sys.exit(windows_main(sys.argv[1:]))
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('iso',type=Path)
    cli.add_argument('sha256')
    cli.add_argument('parent',type=Path)
    cli.add_argument('--size',type=int,default=32)
    cli.add_argument('--guest',type=Path,help='Trusted offline qualification guest only')
    args=cli.parse_args()
    try:
        launch(args.iso,args.sha256,args.parent,args.size,args.guest)
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
