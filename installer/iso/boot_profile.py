"""Export verified signed startup assets for the Windows app, without private keys.

Build on the trusted machine that verified the signed artifacts. Deliver the
printed digest to the owner separately. Never trust a digest from the input.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import struct
import tempfile


def write_profile(output, files):
    """A flat, canonical stream. No archive extraction or executable plugins."""
    if not 1 <= len(files) <= 24 or output.suffix != '.usboot':
        raise ValueError('Expected a new .usboot file')
    h = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        temp = Path(d) / 'profile'
        with temp.open('xb') as f:
            os.fchmod(f.fileno(), 0o600)

            def put(data):
                f.write(data)
                h.update(data)
            put(b'Unsplit-Boot-1\n' + bytes([len(files)]))
            for name, value in sorted(files.items()):
                if not re.fullmatch(r'[a-z][a-z0-9.-]{0,30}', name) or '..' in name:
                    raise ValueError('Invalid asset name')
                data = value.read_bytes() if isinstance(value, Path) else value
                limit = (200 << 20 if name == 'direct.efi' else
                         4 << 20 if name in ('shim.efi', 'manager.efi') else
                         32 << 20 if name == 'menu.efi' or name.endswith('.ko') else 4096)
                if not 0 < len(data) <= limit:
                    raise ValueError('Invalid component size')
                put(bytes([len(name)]) + name.encode('ascii') + struct.pack('<I', len(data)))
                put(data)
            if f.tell() > 256 << 20:
                raise ValueError('Profile exceeds the Windows limit')
            f.flush()
            os.fsync(f.fileno())
        os.link(temp, output)
    return h.hexdigest()


def export(kit, catalog, output, *, ticket=None, retired=None, reviewed=None, stage_from=None):
    import mint_menu
    import mint_modules
    import mint_package
    if os.geteuid() == 0 or not re.fullmatch('[a-f0-9]{64}', catalog):
        raise ValueError('Use an unprivileged builder and a pinned SHA-256 catalog')
    permanent = ticket is not None
    if permanent:
        if reviewed or stage_from or not re.fullmatch('[a-f0-9]{64}', retired or ''):
            raise ValueError('The recurring menu requires the previous ticket and retired file pin')
    elif retired or not re.fullmatch(r'stop09-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.txt', reviewed or ''):
        raise ValueError('Supply the independently reviewed incident filename for this signed session')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)
        info = mint_package.inspect(root, kit, catalog, session=True, permanent=permanent)
        source = root / 'source'
        layout = (source / 'profile').read_text('ascii').split('\nfinal_layout=')[1].strip()
        if not re.fullmatch('[0-9a-f]{64}', layout):
            raise ValueError('Invalid paired disk layout')
        files = {n: root / n for n in (*mint_package.FILES.values(), 'pair', 'owner.der', *mint_modules.MODULES)}
        files.update({'layout': layout.encode(), 'driver-sums': mint_modules.MANIFEST})
        if permanent:
            seed = (source / 'mint-seed').read_bytes()
            if ticket.is_symlink() or not ticket.is_file() or ticket.stat().st_size > 256:
                raise ValueError('Use the reviewed original shutdown request')
            request = ticket.read_bytes()
            fields = request.split()
            if len(fields) != 5:
                raise ValueError('Invalid shutdown request')
            mint_menu.checked_seed(info[2], fields[2].decode('ascii'), request, seed.decode('ascii').strip())
            files.update({'closed.dat': seed, 'menu.env': mint_menu.SETTINGS,
                          'last.env': mint_menu.LAST, 'retired': retired.encode()})
        else:
            files['reviewed'] = reviewed.encode()
            if stage_from is not None:
                if (not (source / 'mint-bitlocker').is_file() or info[5] == stage_from[:32] or
                        not re.fullmatch(r'(?!0{32}:)[0-9a-f]{32}:[0-9a-f]{64}', stage_from)):
                    raise ValueError('Invalid previous build or receipt for protected staging')
                files['stage-from'] = stage_from.encode()
        return write_profile(output, files)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kit', type=Path)
    cli.add_argument('catalog')
    cli.add_argument('output', type=Path)
    cli.add_argument('--ticket', type=Path)
    cli.add_argument('--retired')
    cli.add_argument('--reviewed')
    cli.add_argument('--stage-from')
    print('Verified profile SHA-256', export(**vars(cli.parse_args())))
