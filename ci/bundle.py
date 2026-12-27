"""Assemble distribution assets from one verified native build on the Debian builder."""
import argparse
import datetime as dt
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release
from ci.gate import ASSETS, SOURCES, digest, validate_assets


def run(*args, **opts):
    return subprocess.check_output(args, text=True, **opts).strip()


def packages(record):
    files = set(record.read_text().splitlines())
    if not any(f.startswith('/boot/vmlinuz-') for f in files) or not any('libhivex.so' in f for f in files):
        raise ValueError('Incomplete kernel or restart component inventory')
    # Include static runtime code, GRUB modules, its Unicode font and rendered theme fonts.
    owners = {name: [] for name in ('grub-common', 'grub-efi-amd64-bin', 'fonts-dejavu-core',
                                    'unifont', 'xfonts-unifont', 'libc6-dev', 'libgcc-14-dev')}
    for row in run('dpkg-query', '-S', '--', *sorted(files)).splitlines():
        binary, path = row.split(': ', 1)
        if ',' in binary or path not in files:
            raise ValueError('Ambiguous component ' + row)
        files.remove(path)
        owners.setdefault(binary.split(':')[0], []).append(path)
    if files:
        raise ValueError('Unowned components ' + str(sorted(files)))
    fmt = r'${Package}\t${Version}\t${source:Package}\t${source:Version}\n'
    versions = {}
    for row in run('dpkg-query', '-W', '-f=' + fmt, *sorted(owners)).splitlines():
        name, version, source, revision = row.split('\t')
        if name not in owners or not all([version, source, revision]):
            raise ValueError('Missing package metadata')
        versions[name] = (version, source, revision, sorted(owners[name]))
    if set(owners) != set(versions):
        raise ValueError('Incomplete package inventory')
    return versions


def source_files(versions, cache):
    required = {(src, rev) for _, src, rev, _ in versions.values()}
    # The signed Debian image source contains the signing recipe. Include the
    # underlying kernel sources and Debian patches for the matching binary too.
    kernel = versions['linux-image-6.12.122+deb13-amd64']
    if kernel[:3] != ('6.12.122-1', 'linux-signed-amd64', '6.12.122+1'):
        raise ValueError('Review new kernel and source mapping')
    required.add(('linux', kernel[0]))
    # Resolve the complete set in the signed snapshot indices, including .dsc
    # and all orig/debian tarballs. Recheck cached downloads before packaging.
    index = {}
    data = run('apt-cache', 'showsrc', '--only-source', *sorted({s for s, _ in required}))
    for entry in data.split('\n\n'):
        fields = dict(re.findall(r'^([A-Za-z0-9-]+): (.+)$', entry, re.M))
        pair = (fields.get('Package'), fields.get('Version'))
        if pair not in required:
            continue
        sums = re.search(r'^Checksums-Sha256:\n((?: .+\n?)+)', entry, re.M)
        if not sums:
            raise ValueError('No authenticated hashes for ' + str(pair))
        files = {name: sha for sha, size, name in (line.split() for line in sums[1].splitlines())}
        if not any(name.endswith('.dsc') for name in files) or len(files) < 2:
            raise ValueError('Missing corresponding sources')
        if index.setdefault(pair, files) != files:
            raise ValueError('Conflicting Debian sources')
    if index.keys() != required:
        raise ValueError('Missing Debian sources ' + str(required - index.keys()))
    cache.mkdir(exist_ok=True)
    requested = []
    for (src, rev), files in sorted(index.items()):
        if any(not (cache / f).is_file() for f in files):
            requested.append(src + '=' + rev)
    if requested:
        subprocess.run(['apt-get', '--only-source', '--download-only', 'source', *requested],
                       cwd=cache, check=True)
    for files in index.values():
        for name, sha in files.items():
            if Path(name).name != name or (cache / name).is_symlink() or digest(cache / name) != sha:
                raise ValueError('Unverified source ' + name)
    return index


def notices(versions):
    yield ('Unsplit ' + release.VERSION + '\n\n' + (ROOT / 'LICENSE').read_text() +
           '\nThe MIT notice covers Unsplit source. The installer also contains Debian tools, '
           'shared libraries, a Linux kernel and modules, GRUB and fonts under their respective licenses.\n'
           'Unsplit modifies GRUB display handling. See diagnostic/grub11/display.patch and settle.h, '
           'installer/iso/build-display.sh and ci/Dockerfile in the accompanying Unsplit source ZIP. '
           'The matching Debian sources are in ' + SOURCES + '. See docs/RELEASE.md for build steps.\n')
    for name, (version, src, rev, paths) in sorted(versions.items()):
        yield f'\n=== {name} {version} (Debian source {src} {rev}) ===\n'
        yield '\n'.join(paths) + '\n'
        text = (Path('/usr/share/doc') / name / 'copyright').read_text(encoding='utf-8')
        if not text.strip():
            raise ValueError('Empty copyright file ' + name)
        yield text + '\n'
    for path in sorted(Path('/usr/share/common-licenses').iterdir()):
        if path.is_file() and not path.is_symlink():
            yield '\n=== ' + path.name + ' ===\n' + path.read_text() + '\n'


def spdx(versions, output, sources):
    sha = digest(output / 'Unsplit-Setup.exe')
    def package(key, name, ver, license_id='NOASSERTION'):
        return dict(SPDXID=key, name=name, versionInfo=ver, filesAnalyzed=False,
                    downloadLocation='NOASSERTION', copyrightText='NOASSERTION',
                    licenseConcluded='NOASSERTION', licenseDeclared=license_id)
    root = package('SPDXRef-Installer', 'Unsplit-Setup.exe', release.VERSION)
    root['checksums'] = [dict(algorithm='SHA256', checksumValue=sha)]
    items = [root]
    rel = []
    def add(item, kind, owner=root):
        items.append(item)
        rel.append(dict(spdxElementId=owner['SPDXID'], relationshipType=kind,
                        relatedSpdxElement=item['SPDXID']))
    app = package('SPDXRef-Unsplit','Unsplit',release.VERSION,'MIT')
    add(app, 'CONTAINS')
    for n, (name, (ver, src, rev, paths)) in enumerate(sorted(versions.items()), 1):
        item = package('SPDXRef-Deb-' + str(n), name, ver)
        item['sourceInfo'] = f'Debian {src} {rev}. See THIRD-PARTY-NOTICES.txt for files and licenses.'
        item['supplier'] = 'Organization: Debian'
        add(item, 'CONTAINS')
    for n, ((name, ver), files) in enumerate(sorted(sources.items()), 1):
        src = package('SPDXRef-Source-' + str(n), name, ver)
        src['sourceInfo'] = 'Debian source files in ' + SOURCES + '\n' + '\n'.join(
            val + '  ' + key for key,val in sorted(files.items()))
        src['primaryPackagePurpose'] = 'SOURCE'
        add(src, 'GENERATED_FROM')
    return dict(spdxVersion='SPDX-2.3', dataLicense='CC0-1.0', SPDXID='SPDXRef-DOCUMENT',
                name='Unsplit-' + release.VERSION,
                documentNamespace='https://github.com/syraxius/unsplit/spdx/' + sha,
                creationInfo=dict(created=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                                  creators=['Tool: Unsplit-bundle-' + release.VERSION]),
                documentDescribes=[root['SPDXID']], packages=items, relationships=rel)


def bundle(candidate, output, record, cache):
    subprocess.run(['sha256sum', '--strict', '-c', 'SHA256SUMS'], cwd=candidate, check=True)
    versions = packages(record)
    sources = source_files(versions, cache)
    output.mkdir()
    for name in ASSETS:
        if name.endswith(('.zip','.exe')):
            shutil.copyfile(candidate / name, output / name)
    with tarfile.open(output / SOURCES, 'x') as archive:
        for name in sorted({f for files in sources.values() for f in files}):
            archive.add(cache / name, 'debian/' + name, recursive=False)
    (output / 'THIRD-PARTY-NOTICES.txt').write_text(''.join(notices(versions)))
    document = spdx(versions, output, sources)
    jsonschema.validate(document, json.loads(Path('/spdx-schema.json').read_text()))
    (output / 'SBOM.spdx.json').write_text(json.dumps(document, indent=2) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(digest(output / f) + '  ' + f + '\n' for f in sorted(ASSETS)))
    validate_assets(output)
    print('Verified', len(versions), 'Debian components from',len(sources),'source packages')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('candidate', 'output', 'record', 'cache'):
        parser.add_argument(arg, type=Path)
    bundle(**vars(parser.parse_args()))
