"""Use synthetic reports and tiny files. No network, installer or real hardware."""
import json
import os
import shutil
import subprocess
from pathlib import Path
import tempfile
import unittest

from ci import gate


class GateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in gate.ASSETS:
            (self.root / name).write_bytes(name.encode())
        (self.root / 'SHA256SUMS').write_text(''.join(
            gate.digest(self.root / name) + '  ' + name + '\n' for name in sorted(gate.ASSETS)))
        self.sha = 'b' * 40
        self.build = gate.identity(self.root, self.sha)
        self.comments = {}
        for role in gate.TESTS:
            report = gate.template(self.build, role)
            report.update(machine=role, results=dict.fromkeys(report['results'], 'pass'))
            self.comments[role] = dict(
                user=dict(type='User', id=gate.OWNER_ID),
                issue_url='https://api.github.com/repos/Syraxius/unsplit/issues/42',
                body=json.dumps(report))

    def check(self):
        gate.check_reports(self.build, self.comments)

    def test_complete(self):
        self.check()
        with self.assertRaises(ValueError):
            gate.identity(self.root, 'main')

    def test_tampered_missing_and_extra_files(self):
        extra = self.root / 'private.key'
        extra.touch()
        with self.assertRaises(ValueError):
            gate.validate_assets(self.root)
        extra.unlink()
        for name in gate.ASSETS | {'SHA256SUMS'}:
            file = self.root / name
            data = file.read_bytes()
            file.write_bytes(data+b'x')
            with self.assertRaises(ValueError):
                gate.validate_assets(self.root)
            file.unlink()
            with self.assertRaises(ValueError):
                gate.validate_assets(self.root)
            file.write_bytes(data)

    def test_missing_or_stale(self):
        for role in gate.TESTS:
            comment = self.comments.pop(role)
            with self.assertRaises(ValueError):
                self.check()
            self.comments[role] = comment
            original = comment['body']
            for key in ('version', 'commit', 'manifest_sha256', 'installer_sha256'):
                comment['body'] = original.replace(self.build[key], 'wrong')
                with self.assertRaises(ValueError):
                    self.check()
            comment['body'] = original

    def test_unreviewed_incomplete_or_sensitive(self):
        comment = self.comments['lab']
        original = comment['body']
        for result in ('pending', 'fail', 'skip', 'PASS'):
            comment['body'] = original.replace('"pass"', json.dumps(result), 1)
            with self.assertRaises(ValueError):
                self.check()
        for text in ('"role":"other"', '"raw_log":"unexpected"'):
            comment['body'] = '{' + text + ',' + original[1:]
            with self.assertRaises(ValueError):
                self.check()
        comment['body'] = original.replace('"machine": "lab"', '"machine": "owner"')
        with self.assertRaises(ValueError):
            self.check()

    def test_author_and_repo(self):
        comment = self.comments['lab']
        for key, value in (('user', dict(type='User',id=71)), ('user', dict(type='Bot',id=71)),
                           ('issue_url', 'https://api.github.com/repos/other/unsplit/issues/42')):
            original = comment[key]
            comment[key] = value
            with self.assertRaises(ValueError):
                self.check()
            comment[key] = original

    def test_existing_mint_alone_cannot_qualify_a_new_install(self):
        self.assertEqual(set(self.comments), {'owner', 'lab'})
        comment = self.comments['owner']
        original = comment['body']
        for key in ('iso_install', 'boot_once', 'native_login', 'persistent_write', 'original_intact'):
            report = json.loads(original)
            del report['results'][key]
            comment['body'] = json.dumps(report)
            with self.assertRaises(ValueError):
                self.check()
        comment['body'] = original
        self.comments['owner']['user']['id'] = 71
        with self.assertRaises(ValueError):
            self.check()

    def test_required_workflow(self):
        repo = dict(full_name='Syraxius/unsplit')
        run = dict(repository=repo, head_repository=repo, event='push', head_branch='main', head_sha=self.sha,
                   path='.github/workflows/check.yml', status='completed', conclusion='success')
        gate.check_run(run, self.sha)
        for key, val in dict(head_repository=dict(full_name='fork/unsplit'), event='pull_request',
                             head_branch='dev', head_sha='f'*40, path='other.yml', status='queued',
                             conclusion='failure').items():
            with self.assertRaises(ValueError):
                gate.check_run({**run,key:val}, self.sha)

    @unittest.skipUnless(shutil.which('jq') and os.name == 'posix', 'Linux build with jq')
    def test_draft_verification_and_withdrawal_offline(self):
        # Override gh in a non-exported shell function. This test must never
        # access the network, even when invoked by a maintainer with a token.
        mock = r"""
gh() {
    case "$*" in
        api*/actions/runs/1) cat "$MOCK/run";;
        api*/issues/comments/[23]) cat "$MOCK/${2##*/}";;
        "run download "*) cp -r "$MOCK/assets" "${!#}";;
        "attestation verify "*) echo verify >> "$MOCK/events";;
        api*/commits/*) echo "$GITHUB_SHA";;
        api*/git/matching-refs/tags/*) echo '[]';;
        api*"--paginate --slurp") echo '[[]]';;
        "release create "*)
            [[ "$*" == *"--draft --prerelease"* ]] || return 1
            echo create >> "$MOCK/events"
            ;;
        api*/releases*"--jq "*) echo 5;;
        "api -X PATCH "*"draft=false "*) echo publish >> "$MOCK/events";;
        "api -X PATCH "*"draft=true "*) echo withdraw >> "$MOCK/events";;
        api*/releases/5)
            if grep -q publish "$MOCK/events"; then cat "$MOCK/public"; else cat "$MOCK/draft"; fi
            ;;
        api*/releases/assets/*)
            local idx="${!#}"
            local name
            name=$(jq -r ".assets[${idx##*/}].name" "$MOCK/public")
            if [[ "$name" == Unsplit-Setup.exe ]] && grep -q "$BREAK_AT" "$MOCK/events"; then
                echo corrupted
            else
                cat "$MOCK/assets/$name"
            fi
            ;;
        *) echo "Unexpected test operation" >&2; return 1;;
    esac
}
readonly -f gh
source ci/promote.sh
"""
        # Data lives entirely in the disposable directory. No environment secrets.
        repo = dict(full_name='Syraxius/unsplit')
        run = dict(repository=repo, head_repository=repo, event='push', head_branch='main',
                   head_sha=self.sha, path='.github/workflows/check.yml', status='completed', conclusion='success')
        with tempfile.TemporaryDirectory() as parent:
            folder = Path(parent)
            shutil.copytree(self.root, folder / 'assets')
            (folder / 'run').write_text(json.dumps(run))
            for n, name in enumerate(('owner','lab'),2):
                (folder / str(n)).write_text(json.dumps(self.comments[name]))
            assets = [dict(name=f.name,id=i) for i,f in enumerate(self.root.iterdir())]
            for state in ('draft','public'):
                (folder / state).write_text(json.dumps(dict(draft=state=='draft', prerelease=True,
                    tag_name='v'+gate.VERSION, target_commitish=self.sha, assets=assets)))
            for phase, expected in [('never', ['create','publish']), ('create', ['create']),
                                    ('publish', ['create','publish','withdraw'])]:
                (folder / 'events').write_text('')
                environment = dict(PATH=os.environ['PATH'], MOCK=parent, BREAK_AT=phase,
                    GITHUB_REPOSITORY=repo['full_name'], GITHUB_SHA=self.sha,
                    GITHUB_REF='refs/heads/main', GITHUB_ACTOR_ID=str(gate.OWNER_ID),
                    GITHUB_EVENT_NAME='workflow_dispatch', BUILD_RUN='1', OWNER_RESULT='2',
                    LAB_RESULT='3')
                proc = subprocess.run(['bash','-c',mock], env=environment, cwd=Path(gate.__file__).resolve().parents[1],
                                      timeout=30, capture_output=True, text=True)
                self.assertEqual(proc.returncode==0, phase=='never', proc.stderr)
                self.assertEqual((folder / 'events').read_text().splitlines(), ['verify']*6+expected)
