"""Capture the unmodified ISO's UEFI boot and live screen. No installer input."""
import argparse
import json
from pathlib import Path
import socket
import tempfile
import time

from vm import launch


def observe(directory, proc, wait=110):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(90)
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError('VM failed to start')
            try:
                sock.connect(str(directory/'qmp.sock'))
                break
            except (FileNotFoundError,ConnectionRefusedError):
                time.sleep(.1)
        stream=sock.makefile('rb')
        if 'QMP' not in json.loads(stream.readline()):
            raise RuntimeError('No QMP')
        def execute(cmd,**kwargs):
            sock.sendall(json.dumps(dict(execute=cmd,arguments=kwargs)).encode()+b'\n')
            while True:
                result=json.loads(stream.readline())
                if 'error' in result:
                    raise RuntimeError(str(result))
                if 'return' in result:
                    return result['return']
        execute('qmp_capabilities')
        devices = execute('query-block')
        drives={d['device']:d['inserted'] for d in devices if d.get('device') in ('opt','target')}
        if (set(drives)!={'opt','target'} or not drives['opt']['ro'] or drives['target']['ro']
                or any(d['inserted']['drv']!='raw' for d in devices)
                or any(not d['inserted']['ro'] and d['device']!='target' and
                       not d['inserted']['file'].endswith('uefi.fd') for d in devices)):
            raise ValueError('Unexpected VM storage')
        (directory/'devices.json').write_text(json.dumps(devices,indent=2))
        start=time.monotonic()
        for at in sorted({6,18,65,110,wait}):
            time.sleep(max(0,at-time.monotonic()+start))
            execute('screendump',filename=f'view-{at}.ppm')
            if at == 6:
                execute("send-key", keys=[{"type":"qcode","data":"ret"}])
        execute('quit')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('media',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument("--wait",type=int,default=110,choices=range(110,301),metavar="SECONDS")
    parser.add_argument('variants',nargs='*')
    args=parser.parse_args()
    for name,sha in json.loads(Path(__file__).with_name('catalog.json').read_text()).items():
        if args.variants and not any(v in name for v in args.variants):
            continue
        iso=args.media/name
        if not iso.is_file():
            print('Missing',name,flush=True)
            continue
        dest=args.results/name.removesuffix('.iso')
        dest.mkdir(parents=True)
        print(name,flush=True)
        with tempfile.TemporaryDirectory(prefix='iso-') as tmp:
            try:
                launch(iso,sha,Path(tmp),16,smoke=lambda path, proc: observe(path,proc,args.wait))
            finally:
                for file in Path(tmp).glob('vm-*/*'):
                    if file.suffix in ('.json','.log','.ppm'):
                        (dest/file.name).write_bytes(file.read_bytes())


if __name__=='__main__':
    main()
