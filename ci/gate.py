"""Fail closed on changed assets, candidate identity, missing results or unreviewed tests."""
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release import VERSION

REPO = 'syraxius/unsplit'
OWNER_ID = 8336849
SETUP = 'Unsplit-Setup.exe'
SOURCES = f'unsplit-{VERSION}-debian-sources.tar'
ASSETS = {SETUP, f'unsplit-{VERSION}.zip', SOURCES, 'SBOM.spdx.json', 'THIRD-PARTY-NOTICES.txt'}
TESTS = {
    'owner': 'upgrade existing_mint signed_boot shutdown windows_return windows_recovery',
    'independent': ('clean_install iso_install migration original_intact boot_once activation '
                    'three_clean_boots storage_refusal deletion_confirmation delete_disposable '
                    'bootloader_remove windows_return windows_recovery uninstall'),
    'lab': 'debian_installer uefi_login migration native_boot shared_capacity clean_shutdown recovery',
}


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def validate_assets(path):
    require(not path.is_symlink() and {p.name for p in path.iterdir()} == ASSETS | {'SHA256SUMS'},
            'Missing or unexpected release files')
    for p in path.iterdir():
        require(not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1 and
                0 < p.stat().st_size < 2**31, 'Invalid release file')
    expected = ''.join(digest(path / name) + '  ' + name + '\n' for name in sorted(ASSETS))
    require((path / 'SHA256SUMS').read_bytes() == expected.encode(), 'Asset digest mismatch')
    return {'installer_sha256': digest(path / SETUP), 'manifest_sha256': digest(path / 'SHA256SUMS')}


def identity(folder, commit):
    require(re.fullmatch('[0-9a-f]{40}', commit), 'Expected a full source commit')
    return dict(version=VERSION, commit=commit, **validate_assets(folder))


def template(build, role):
    return dict(**build, role=role, machine='replace-me', results=dict.fromkeys(TESTS[role].split(), 'pending'))


def unique(pairs):
    out = dict(pairs)
    require(len(out) == len(pairs), 'Duplicate report field')
    return out


def check_reports(build, comments):
    # Use the GitHub-authenticated authors, never identities asserted in the JSON.
    require(set(comments) == set(TESTS), 'Incomplete qualification')
    machines = set()
    for role, comment in comments.items():
        author = comment['user']
        require(author['type'] == 'User' and type(author['id']) is int and author['id'] > 0 and
                (author['id'] == OWNER_ID) == (role != 'independent'), 'Wrong report author')
        require(re.fullmatch(r'https://api.github.com/repos/syraxius/unsplit/issues/[1-9][0-9]*',
                             comment['issue_url'], re.I), 'Wrong repository')
        body = comment['body'].strip()
        require(len(body) <= 3000, 'Expected a redacted report only')
        report = json.loads(body, object_pairs_hook=unique)
        expected = template(build, role)
        machine = report['machine']
        require(machine != 'replace-me' and re.fullmatch(r'[a-z][a-z0-9-]{2,31}', machine)
                and machine not in machines, 'Use distinct anonymous machine labels')
        machines.add(machine)
        expected.update(machine=machine, results=dict.fromkeys(TESTS[role].split(), 'pass'))
        require(report == expected, 'Incomplete, changed or non-passing ' + role + ' report')


def check_run(run, sha):
    require(run['repository']['full_name'].lower() == REPO and run['head_repository']['full_name'].lower() == REPO
            and run['event'] == 'push' and run['head_branch'] == 'main' and run['head_sha'] == sha
            and run['path'] == '.github/workflows/check.yml' and run['conclusion'] == 'success'
            and run['status'] == 'completed', 'Expected the successful trusted main build of this commit')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('commit')
    parser.add_argument('--template', choices=TESTS)
    parser.add_argument('--review', type=Path)
    args = parser.parse_args()
    build = identity(args.folder, args.commit)
    if args.review:
        def load(name):
            return json.loads((args.review / (name + '.json')).read_text())
        check_run(load('run'), args.commit)
        check_reports(build, {role:load(role) for role in TESTS})
    print(json.dumps(template(build, args.template) if args.template else build, indent=2))
