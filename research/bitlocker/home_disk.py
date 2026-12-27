"""Isolated Home / Mint virtual data disk. All paths are private lab fixtures."""
from contextlib import chdir
from pathlib import Path
import hashlib
import os
import re
import subprocess as sp
import uuid

import lab

HERE = Path(__file__).resolve().parent


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def regular(path):
    return (not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1
            and path.stat().st_uid == os.getuid())


def private():
    for folder in (Path('.'), Path('../winpc'), Path('../mint')):
        require(not folder.is_symlink() and folder.stat().st_mode & 0o077 == 0
                and folder.stat().st_uid == os.getuid() and os.geteuid() != 0
                and not (folder/'tpm.sock').exists(), 'Expected a stopped private guest')


def template(stage, disk_hash, previous='', target=''):
    require(stage in ('start', 'add', 'retire', 'release', 'verify'), 'Wrong Windows stage')
    require(re.fullmatch('[a-f0-9]{64}', disk_hash), 'Invalid VHDX digest')
    for item, needed in [(previous, stage != 'start'), (target, stage == 'retire')]:
        require(re.fullmatch('[a-f0-9]{32}', item) if needed else not item, 'Invalid slot')
    require(not target or target != previous, 'Pairing must use a new slot')
    esp, part, drive = (str(uuid.UUID(x)) for x in Path('../mint/ids').read_text().splitlines())
    require(len(set([esp, part, drive])) == 3 and all(uuid.UUID(v).int for v in (esp, part, drive)),
            'Duplicate or empty lab GUIDs')
    script = (HERE/'home-volume.ps1').read_text()
    for name, value in [('PART', part), ('DRIVE', drive), ('SHA', disk_hash), ('SHORT', part[:8]),
                        ('STAGE', stage), ('PREVIOUS', previous), ('NEXT', target)]:
        require('@'+name+'@' in script, 'Changed Windows fixture')
        script = script.replace('@'+name+'@', value)
    return script


def transition(stage, old, new):
    # The last Windows-only password must never be sent to the Linux prompt.
    allowed = {'start': [('', 'first')], 'add': [('first','second'), ('second','third')],
               'retire': [('first','second')], 'release': [('second','third')],
               'verify': [('third','')]}
    require((old,new) in allowed.get(stage, ()), 'Invalid fixture transition')


def receipt(stage, report):
    expected = {'start': 'encrypted data volume', 'add': 'both protectors retained',
                'retire': 'replacement unlocked', 'release': 'replacement unlocked',
                'verify': 'Windows recovery and Linux data retained'}
    markers = ['Windows fixture', expected[stage]]
    if stage != 'start':
        markers.append('Windows NTFS scan and Mint receipt')
    if stage == 'retire':
        markers.append('approved one new pairing')
    require(all('PASS '+marker in report for marker in markers)
            and 'Windows check stopped' not in report and 'FAIL' not in report
            and not re.search(r'[0-9]{6}(?:-?[0-9]{6}){7}', report),
            'Missing or invalid Windows receipt')


def windows(case, stage, old='', new='', previous='', target=''):
    private()
    transition(stage,old,new)
    require(re.fullmatch('[a-z][a-z0-9]{1,20}', case), 'Invalid run name')
    with chdir('../winpc'):
        # Use the VHDX's actual bytes after each Windows dismount, which may change metadata.
        require(regular(Path('data.raw')) and Path('data.raw').stat().st_size == 25 << 30,
                'Unexpected guest USB')
        with sp.Popen(['ntfscat', 'data.raw', '/Lab.vhdx'], stdout=sp.PIPE) as proc:
            with proc.stdout as body:
                digest = hashlib.file_digest(body, 'sha256').hexdigest()
            require(proc.wait() == 0, 'Cannot read VHDX')
        script = template(stage, digest, previous, target)
        out = stage in ('start', 'add')
        aux = case+'.raw'
        require(not Path(aux).exists() and not Path(case+'.txt').exists(), 'Reused auxiliary media')
        lab.token(aux)
        Path('probe.ps1').write_text(script, newline='\r\n')
        lab.run('mcopy', '-i', aux, 'probe.ps1', '::/probe.ps1')
        for label, src, ext in [('previous', old, 'id'),
                                ('previous', old if stage in ('add','verify') else '', 'txt'),
                                ('new', new if not out else '', 'id'),
                                ('new', new if not out else '', 'txt')]:
            if src:
                path = Path(src+'.'+ext)
                require(regular(path) and not path.stat().st_mode & 0o077, 'Invalid test key path')
                lab.run('mcopy', '-i', aux, path, '::/'+label+'.'+ext)
        if out:
            require(not any(Path(new+'.'+ext).exists() for ext in ('txt','id')), 'Existing key')
        lab.boot(case, aux, home=True, data=True)
        report = lab.receipt(aux, 'result.log')
        receipt(stage,report)
        for line in report.splitlines():
            if re.fullmatch(r'PASS [a-zA-Z ]+|Windows check stopped [a-zA-Z]+ line [0-9]+', line):
                print(line, flush=True)
        if out:
            for ext in ('txt','id'):
                path = Path(new+'.'+ext)
                lab.run('mcopy', '-i', aux, '::/fresh.'+ext, path)
                path.chmod(0o600)
        Path(aux).unlink()


def to_windows():
    """Convert the entire throwaway GPT and check both transfers before replacing it."""
    private()
    import home_guest as guest
    guest.check()
    with chdir('../winpc'):
        image = Path('transfer.vhdx')
        media = Path('transfer.raw')
        require(not image.exists() and not media.exists(), 'Unfinished transfer')
        src = '../mint/guest.raw'
        lab.run('qemu-img','convert','-f','raw','-O','vhdx','-o',
                'subformat=dynamic,block_size=1048576',src,image)
        lab.run('qemu-img','compare','-f','raw','-F','vhdx',src,image)
        with media.open('xb') as f:
            f.truncate(25 << 30)
        lab.run('mkntfs','-qQF','-s','512','-p','0','-H','255','-S','63','-L','UNLABDATA',media)
        lab.run('ntfscp','-f',media,image,'/Lab.vhdx')
        with sp.Popen(['ntfscat',media,'/Lab.vhdx'],stdout=sp.PIPE) as proc:
            with proc.stdout as body:
                require(hashlib.file_digest(body,'sha256').hexdigest() == guest.digest(image),
                        'VHDX transfer mismatch')
            require(proc.wait() == 0, 'Could not read VHDX')
        media.replace('data.raw')
        image.unlink()
        print('PASS Windows transfer', flush=True)


def to_mint():
    private()
    import home_guest as guest
    image = Path('received.vhdx')
    with image.open('xb') as f:
        sp.run(['ntfscat','../winpc/data.raw','/Lab.vhdx'], stdout=f, check=True)
    target = Path('received.raw')
    require(not target.exists(), 'Pending raw transfer')
    lab.run('qemu-img','convert','-f','vhdx','-O','raw',image,target)
    lab.run('qemu-img','compare','-f','vhdx','-F','raw',image,target)
    guest.check(target)
    target.replace('guest.raw')
    image.unlink()
    print('PASS Mint transfer', flush=True)
