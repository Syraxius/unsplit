"""Offline negative controls. No Windows media, device access, or real keys."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch
import uuid

import home_disk as transfer
import home_guest as guest
import system_trial


class HomeLifecycle(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work=Path(folder.name)
        self.slot='1'*32
        self.next='2'*32

    def test_template_constraints(self):
        ids='\n'.join(str(uuid.uuid4()) for i in range(3))
        with patch.object(Path,'read_text',autospec=True,side_effect=[ids, (transfer.HERE/'home-volume.ps1').read_text()]):
            script=transfer.template('retire','a'*64,self.slot,self.next)
        self.assertNotIn('@PART@',script)
        for marker in ('.IsBoot','.IsSystem','File Backed Virtual','UNSPLIT-DISPOSABLE.txt','Get-FileHash'):
            self.assertIn(marker,script)
        change=script.index('Call DeleteKeyProtector')
        self.assertLess(script.index("Unlock 'new.txt'"),change)
        self.assertLess(script.index('Require-Set @($current,$candidate)'),change)
        self.assertGreater(script.index('Require-Set @($candidate)'),change)
        self.assertGreater(script.index('WriteAllText($path+'),change)

    def test_windows_recovery_only_accepts_matching_challenge(self):
        challenge=system_trial.challenge
        self.assertTrue(challenge('BITLOCKER RECOVERY KEY ID 102ACDEF-ABCD','102ACDEF'))
        for screen in ('KEY 102ACDEF', 'RECOVERY KEY 102ACDEF0','RECOVERY KEY 11111111',
                       'RECOVERY 102ACDEF',''):
            self.assertFalse(challenge(screen,'102ACDEF'))
        self.assertFalse(challenge('RECOVERY KEY 01234567','.*'))

    def test_replacement_precedes_retirement_and_recovery_precedes_cleanup(self):
        with patch.object(system_trial,'initialize'),patch.object(system_trial,'build'), \
                patch.object(system_trial,'check_efi',return_value='same'), \
                patch.object(system_trial,'windows') as windows,patch.object(system_trial,'linux') as linux, \
                patch('builtins.print'):
            history=Mock()
            history.attach_mock(windows,'windows')
            history.attach_mock(linux,'linux')
            system_trial.scenario()
            order=history.mock_calls
            old,new=system_trial.original,system_trial.replacement
            sequence=[call.windows('upgrade','upgrade',new),
                call.linux(new,'newboot',name='second'),call.linux(new,'newrepeat'),
                call.windows('retire','retire',old),call.linux(old,'revoked',deny=True),
                call.windows('confirm','confirm',new),call.windows('remove','remove',new),
                call.linux(new,'retired',deny=True),call.windows('recovery','recovery'),
                call.windows('cleanfirst','clean',old),call.windows('cleansecond','clean',new),
                call.windows('final','verify')]
            self.assertEqual(order[-len(sequence):],sequence)
        for forbidden in ('first','second','reserve'):
            with self.assertRaises(ValueError),patch.object(transfer,'private'):
                system_trial.linux(new if forbidden=='first' else old,'recovery',name=forbidden)

    def test_stale_or_unknown_input(self):
        for stage, sha, prev, target in [
                ('unknown','a'*64,'',''), ('start','x'*64,'',''),
                ('retire','a'*64,self.slot,self.slot), ('retire','a'*64,self.slot,''),
                ('release','a'*64,self.slot,self.next), ('verify','a'*64,'bad','')]:
            with self.assertRaises(ValueError):
                transfer.template(stage,sha,prev,target)
        for ids in (['0'*32]*3, ['1'*32,'2'*32,'0'*32], ['1'*32,'1'*32,'2'*32]):
            with patch.object(Path,'read_text',return_value='\n'.join(ids)), self.assertRaises(ValueError):
                transfer.template('start','a'*64)

    def test_cannot_retire_the_final_windows_key(self):
        for step, old, new in [('retire','first','second'), ('release','second','third')]:
            transfer.transition(step,old,new)
            for bad in [(old,old),(new,old),('third',''),(old,''),('',''),('first','third')]:
                with self.assertRaises(ValueError):
                    transfer.transition(step,*bad)

    def test_receipts_require_every_step_and_no_secret(self):
        lines=['PASS Windows fixture','PASS replacement unlocked alone and previous protector retired',
               'PASS approved one new pairing','PASS Windows NTFS scan and Mint receipt']
        report='\n'.join(lines)
        transfer.receipt('retire',report)
        for line in lines:
            with self.assertRaises(ValueError):
                transfer.receipt('retire',report.replace(line,''))
        for bad in ('0'*48,'-'.join(['000011']*8),'FAIL','Windows check stopped'):
            with self.assertRaises(ValueError):
                transfer.receipt('retire',report+'\n'+bad)

    def test_removal_stops_on_unrecognized_slot(self):
        work=self.work
        (work/'overlay').mkdir()
        (work/'overlay/bound-root').write_text(self.slot)
        (work/'direct.efi').write_bytes(b'direct')
        (work/'menu.efi').write_bytes(b'menu')
        (work/'seal.sha256').write_text('a'*64)
        base='::/EFI/Unsplit-'+self.slot
        hashes={base+'/linux.efi':guest.digest(work/'direct.efi'),
                base+'/grubx64.efi':guest.digest(work/'menu.efi'),
                base+'/shimx64.efi':guest.SHIM, base+'/startup.cred':'a'*64}
        with patch.object(guest.sp,'check_output') as listing, patch.object(
                guest,'fat_hash',side_effect=lambda volume,path:hashes[path]):
            listing.return_value='\n'.join(hashes)
            self.assertEqual(guest.validate_slot('fake',work)[0],base)
            hashes[base+'/startup.cred']='b'*64
            with self.assertRaisesRegex(ValueError,'Changed'):
                guest.validate_slot('fake',work)
            listing.return_value+='\n'+base+'/startup.cred.new'
            with self.assertRaisesRegex(ValueError,'Unknown'):
                guest.validate_slot('fake',work)

    def test_no_removal_without_fresh_rejection(self):
        with patch.object(guest,'check'), patch.object(guest,'slot',side_effect=lambda work:work), \
                patch.object(guest,'digest',return_value='a'*64), patch.object(guest,'run') as run:
            for evidence in [None,'b'*64]:
                with self.assertRaisesRegex(ValueError,'Missing rejection'):
                    guest.remove_pairings(self.slot,self.next,evidence)
            run.assert_not_called()
