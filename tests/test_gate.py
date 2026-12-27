"""Use synthetic reports and tiny files. No network, installer or real hardware."""
import json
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
                user=dict(type='User', id=71 if role == 'independent' else gate.OWNER_ID),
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
        comment = self.comments['independent']
        original = comment['body']
        for result in ('pending', 'fail', 'skip', 'PASS'):
            comment['body'] = original.replace('"pass"', json.dumps(result), 1)
            with self.assertRaises(ValueError):
                self.check()
        for text in ('"role":"other"', '"raw_log":"unexpected"'):
            comment['body'] = '{' + text + ',' + original[1:]
            with self.assertRaises(ValueError):
                self.check()
        comment['body'] = original.replace('"machine": "independent"', '"machine": "owner"')
        with self.assertRaises(ValueError):
            self.check()

    def test_author_and_repo(self):
        comment = self.comments['independent']
        for key, value in (('user', self.comments['owner']['user']), ('user', dict(type='Bot',id=71)),
                           ('issue_url', 'https://api.github.com/repos/other/unsplit/issues/42')):
            original = comment[key]
            comment[key] = value
            with self.assertRaises(ValueError):
                self.check()
            comment[key] = original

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
