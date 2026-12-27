"""Fast negative controls for the disposable disk harness. No disk or TPM required."""
from pathlib import Path
import tempfile
import unittest

import fixture_input


class FixtureInputTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root/'lab-pass'
        self.value = b'-'.join([b'000011']*8)
        self.path.write_bytes(self.value)
        self.log = self.root/'enroll.log'
        self.prompt = b'LAB awaiting pairing choice\n'
        self.log.write_bytes(self.prompt)
        self.disk = self.root/'disk.raw'
        self.disk.write_bytes(b'example')

    def test_strict_input(self):
        self.assertEqual(fixture_input.password(self.path),self.value)
        for invalid in (b'',self.value+b'\n',self.value[:-1],self.value.replace(b'-',b' '),
                        self.value.replace(b'0',b'o')):
            self.path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                fixture_input.password(self.path)

    def test_no_input_on_later_boot(self):
        for case in ('resume','partial-seal','other-tpm'):
            self.assertIsNone(fixture_input.keyboard(case,self.path))
        fixture_input.check_output(self.root,'enroll',self.path,True)
        with self.assertRaisesRegex(RuntimeError,'prompt count'):
            fixture_input.check_output(self.root,'enroll',self.path,False)
        self.log.write_bytes(self.prompt*2)
        with self.assertRaisesRegex(RuntimeError,'prompt count'):
            fixture_input.check_output(self.root,'enroll',self.path,True)

    def test_disclosure_is_a_failure(self):
        for secret in (self.value,self.value.replace(b'-',b'')):
            self.log.write_bytes(self.prompt+secret)
            with self.assertRaisesRegex(RuntimeError,'guest log'):
                fixture_input.check_output(self.root,'enroll',self.path,True)
            self.log.write_bytes(self.prompt)
            self.disk.write_bytes(b'x'*((1<<20)-5)+secret)
            with self.assertRaisesRegex(RuntimeError,'on disk'):
                fixture_input.check_output(self.root,'enroll',self.path,True)
