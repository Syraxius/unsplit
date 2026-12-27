"""Fail-closed checks for the separately signed Mint profile. No mounts or firmware."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DIAG = ROOT/'diagnostic'
if os.name == 'posix':
    with patch.object(sys,'path',[str(ROOT/'installer/iso'),*sys.path]):
        import mint_secure as mint
        import mint_kernel
        import mint_package
        import mint_bitlocker
        import mint_menu


@unittest.skipUnless(os.name == 'posix','POSIX init scripts')
class SignedMint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_menu_only_accepts_the_witnessed_session(self):
        image='12345678-3344-5566-7788-99aabbccddee'
        build='1'*32
        request=('Mint-2 '+image+' '+build+' '+'2'*32+' '+'3'*64+'\n').encode()
        digest=hashlib.sha256(b'mint-checked '+request).hexdigest()
        self.assertEqual(mint_menu.checked_seed(image,build,request,digest),digest)
        for bad in (request[:-1],request+b'\n',request.replace(b'2'*32,b'0'*32),
                    request.replace(b'1'*32,b'4'*32),request.replace(b'12345678-',b'01234567-')):
            with self.assertRaises(ValueError):
                mint_menu.checked_seed(image,build,bad,hashlib.sha256(b'mint-checked '+bad).hexdigest())
        with self.assertRaises(ValueError):
            mint_menu.checked_seed(image,build,request,'4'*64)

    def test_menu_can_only_load_mint_after_arming_shutdown(self):
        esp='12345678-3344-5566-7788-99aabbccddee'
        menu=mint_menu.config(esp,'1'*32,'2'*32)
        with self.assertRaises(ValueError):
            mint_menu.config(esp,'1'*32,'1'*32)
        for block in (mint_menu.SETTINGS,mint_menu.LAST):
            self.assertEqual(len(block),1024)
        self.assertEqual(menu.count('chainloader '),2)
        entry=menu.split('--id linux {')[1].split('submenu ')[0]
        order=['if [ "$us_ready" = yes ]','sha256sum --check','set us_last=waiting',
               'save_env','load_env','if [ "$us_last" = waiting ]','chainloader ']
        positions=[entry.index(item) for item in order]
        self.assertEqual(sorted(positions),positions)
        signed=mint_menu.scripts(DIAG)
        self.assertNotIn(b'Save this shutdown code',signed['shutdown'])
        self.assertIn(b'/menu-proof commit /expected',signed['shutdown'])
        self.assertIn(b'/bin/mint-servicing',signed['secure-mint'])
        self.assertIn(b'/menu-proof read',signed['secure-mint'])
        self.assertNotIn(b'mint-permanent',(DIAG/'internal-init').read_bytes())

    def test_pinned_update_manifest(self):
        items = ['kernel','mint.img','modules/nvme.ko','modules/ntfs3.ko']
        data = mint.RELEASE+'\n'+''.join('0'*64+'  '+item+'\n' for item in items)
        self.assertEqual(list(mint_kernel.kernel_list(data)[1]),items)
        for invalid in (data.replace('mint.img','../mint.img'),data.replace('nvme.ko','extra.ko'),
                        data+'1'*64+'  kernel\n',data.replace('kernel','module/other.ko'),
                        data.replace(mint.RELEASE,'6.14.0-37-generic; true')):
            with self.assertRaises(ValueError):
                mint_kernel.kernel_list(invalid)

    def test_versioned_kit_pairing(self):
        a,b = self.root/'current',self.root/'old'
        for directory in (a,b):
            directory.mkdir()
            for name in ('owner.der','driver.der','shim.efi','manager.efi'):
                (directory/name).write_bytes(name.encode())
        ids = ['%08d-3344-5566-7788-99aabbccddee'%i for i in range(3)]
        common = ['Mint-2',*ids,'d'*64]
        first = [*common,mint.RELEASE,'1'*32,'2'*32]
        prior = [*common,'6.14.0-37-generic','3'*32,'4'*32]
        (a/'pair').write_text('\n'.join(first)+'\n')
        (b/'pair').write_text('\n'.join(prior)+'\n')
        mint_package.verify_pair(a,b)
        for i in range(1,len(prior)):
            wrong = prior.copy()
            wrong[i] = first[i] if i>=5 else ('e'*64 if i==4 else '11111111-2222-3333-4444-555555555555')
            (b/'pair').write_text('\n'.join(wrong)+'\n')
            with self.assertRaises(ValueError):
                mint_package.verify_pair(a,b)
        (b/'pair').write_text('\n'.join(prior)+'\n')
        (a/'owner.der').write_bytes(b'other')
        with self.assertRaises(ValueError):
            mint_package.verify_pair(a,b)

    def test_request_must_match_build_and_prior_close(self):
        secure = (DIAG/'mint-secure').read_text()
        code = secure[secure.index('check_mint_request()'):secure.index('consume_mint_request()')]
        code = code.replace('/mint-build','./mint-build').replace('/bin/cmp','cmp').replace('/bin/sha256sum','sha256sum')
        script = 'dir=ram;dest=host;new_uuid=image;stop() { exit 19; }\n'+code+'check_mint_request\n'
        def check(ok):
            self.assertEqual(subprocess.run(['sh','-ec',script],cwd=self.root).returncode,0 if ok else 19)
        host = self.root/'host'
        host.mkdir()
        (self.root/'ram').mkdir()
        (self.root/'mint-build').write_text('a'*32+'\n')
        (host/'closed').write_text('image\n')
        request = host/'mint-request'
        data = 'Mint-2 image '+'a'*32+' '+'b'*32+' '+hashlib.sha256(b'image\n').hexdigest()+'\n'
        check(False)
        for bad in (data[:-1],data+'x',data.replace('a'*32,'b'*32),data.replace('b'*32,'0'*32)):
            request.write_text(bad)
            check(False)
        request.write_text(data)
        check(True)
        request.write_text(data.replace('b'*32,'c'*32))
        check(False)
        request.write_text(data)
        (host/'closed').write_text('changed\n')
        check(False)
        (host/'closed').write_text('image\n')
        (host/'stop09-test.txt').touch()
        check(False)

    def test_driver_policy(self):
        masks = ('systemd-hibernate.service udisks2.service sleep.target hibernate.target '
                 'suspend.target hybrid-sleep.target suspend-then-hibernate.target fstrim.timer '
                 'casper-md5check.service apt-daily-upgrade.timer apt-daily-upgrade.service fwupd.service')
        original = ('ro noresume rdinit=/init efi=noruntime fstab=no systemd.gpt_auto=no '
                    'systemd.swap=no console=tty0 quiet '+' '.join('systemd.mask='+x for x in masks.split()))
        updated = mint.cmdline(original).split()
        self.assertNotIn('efi=noruntime',updated)
        self.assertIn('module.sig_enforce=1',updated)
        self.assertEqual(updated.count('splash'),1)
        self.assertEqual(mint.cmdline(original+' splash').split(), updated)
        for bad in (' init=/bin/sh',' module.sig_enforce=0',' systemd.mask=basic.target',' ro',
                    ' lockdown=none',' efi=runtime',' root=/dev/sda',' splash splash',' splash=custom'):
            with self.assertRaises(ValueError):
                mint.cmdline(original+bad)
        with self.assertRaises(ValueError):
            mint.cmdline(original.replace('noresume',''))

    def test_profile(self):
        image = 'ae65eb5d-b31c-467b-909a-bad65ceadf61'
        expected = hashlib.sha256((image+'\n').encode()).hexdigest()
        sha = 'a'*64
        valid = (f'release={mint.RELEASE}\npair={sha}\nlayout={sha}\ntoken={sha}\n'
                 f'lab=0\nreuse_only=1\nimage_uuid_hash={expected}\nnew_uuid={image}\nfinal_layout={sha}\n')
        path = self.root/'profile'
        path.write_text(valid)
        self.assertEqual(mint.profile(self.root),image)
        for bad in (valid+'lab=1\n',valid.replace('lab=0','lab=1'),valid.replace(expected,sha),
                    valid.replace('reuse_only=1','reuse_only=0'),valid.replace(image,'$(true)')):
            path.write_text(bad)
            with self.assertRaises(ValueError):
                mint.profile(self.root)
        with self.assertRaises(ValueError):
            mint.secure_handoff(path)

    def test_only_module_certificate(self):
        def key(eku):
            with patch.object(mint.sp,'check_output',side_effect=[eku,'AA:'*19+'AA']):
                return mint.driver_id('public.der')
        self.assertEqual(key('Code Signing, 1.3.6.1.4.1.2312.16.1.2'),'aa'*20)
        with self.assertRaises(ValueError):
            key('Code Signing')

    def test_readonly_preflight(self):
        source = (DIAG/'internal-init').read_text()
        guards = source[source.index('for d in run dev proc sys etc boot usr;'):source.index(
            '[ "$(/bin/sha256sum "/newroot/boot')]
        self.assertLess(source.index(guards),source.index('/bin/blockdev --setrw'))
        for name in 'run dev proc sys etc boot usr/lib/systemd usr/lib/modules/pin'.split():
            (self.root/name).mkdir(parents=True)
        (self.root/'usr/lib/systemd/systemd').touch(mode=0o755)
        def check():
            return subprocess.run(['sh','-ec','release=pin\nstop() { exit 19; }\n'+
                                   guards.replace('/newroot/','./')+'exit 0'],cwd=self.root).returncode
        self.assertEqual(check(),19)
        (self.root/'etc/fstab').touch()
        self.assertEqual(check(),0)
        (self.root/'usr/lib/systemd/systemd').unlink()
        self.assertEqual(check(),19)
        stage = (DIAG/'mint-start').read_text()
        test = stage[stage.index('[ -x usr/bin/run-init'):stage.index('# Inherit the early mounts')]
        for name in ('init-top','init-bottom'):
            directory = self.root/'scripts'/name
            directory.mkdir(parents=True)
            (directory/'udev').touch(mode=0o755)
        self.assertEqual(subprocess.run(['sh','-ec',test+'exit 0'],cwd=self.root).returncode,1)

    def test_protected_session_is_explicit_and_distinct(self):
        options=mint_bitlocker.check_options
        self.assertFalse(options(True,None,None))
        self.assertTrue(options(True,'AB12-cD34','pkg'))
        for volume in (None,'none','0000-0000','AB12-CD3','ab12-cd34\n','secret.bek','/dev/sda'):
            with self.assertRaises(ValueError):
                options(True,volume,'pkg')
        for args in ((False,'a123-45be','pkg'), (True,None,'pkg'), (True,'a123-45be',None)):
            with self.assertRaises(ValueError):
                options(*args)
        for name in mint_bitlocker.FILES:
            path=self.root/name
            path.parent.mkdir(exist_ok=True)
            path.symlink_to('missing')
            with self.assertRaises(ValueError):
                mint_bitlocker.require_plain(self.root)
            path.unlink()
        mint_bitlocker.require_plain(self.root)
        header='Mint-BitLocker-1\n'
        rows=['00000000-0000-0000-0000-00000000000'+str(i) for i in range(1,4)]
        text=header+'\n'.join([*rows,'a'*64,mint.RELEASE,'b'*32,'c'*32])+'\n'
        self.assertEqual(mint_package.pairing(text,protected=True)[-2:],
                         ('b'*32,'c'*32))
        with self.assertRaises(ValueError):
            mint_package.pairing(text)
        with self.assertRaises(ValueError):
            mint_package.pairing(text.replace(header,'Mint-2\n'),protected=True)

    def test_recovery_build_binds_public_id_and_excludes_other_profiles(self):
        ident='abc12345-1111-2222-3333-444444444444'
        volume=mint_bitlocker.recovery_volume(ident.upper())
        self.assertTrue(mint_bitlocker.check_options(True,volume,'package'))
        self.assertEqual(volume,'recovery-'+ident.replace('-',''))
        for value in ('1'*48, '0'*32,'00000000-0000-0000-0000-000000000000',ident+'\n','ab12-cd34'):
            with self.assertRaises(ValueError):
                mint_bitlocker.recovery_volume(value)
        for args in ((False,volume,'pkg'),(True,volume,None),(True,'recovery-'+'0'*32,'pkg')):
            with self.assertRaises(ValueError):
                mint_bitlocker.check_options(*args)
        header=mint_bitlocker.version(volume)
        rows=['00000000-0000-0000-0000-00000000000'+str(i) for i in range(1,4)]
        text='\n'.join([header,*rows,'a'*64,mint.RELEASE,'b'*32,'c'*32])+'\n'
        self.assertEqual(mint_package.pairing(text,protected=True,volume=volume)[:3],tuple(rows))
        for options in ({},{'protected':True},{'protected':False,'volume':volume},
                        {'protected':True,'volume':volume[:-1]+'1'}):
            with self.assertRaises(ValueError):
                mint_package.pairing(text,**options)
        (self.root/'bin').mkdir()
        (self.root/'bound-part').write_text(rows[1])
        with patch.object(mint_bitlocker,'prompt_binary',return_value=b'local input reader'):
            mint_bitlocker.bind_credential(self.root,volume,'b'*32)
        self.assertEqual((self.root/'key-volume').read_text(),volume+'\n')
        self.assertTrue(os.access(self.root/mint_bitlocker.PROMPT,os.X_OK))
        with self.assertRaisesRegex(ValueError,'Unexpected local prompt'):
            mint_bitlocker.validate(self.root,'b'*32,'1234-abcd')
        for name in ('key-volume','bound-root'):(self.root/name).unlink()
        with self.assertRaises(ValueError):
            mint_bitlocker.require_plain(self.root)

    def test_bitlocker_has_no_unmeasured_or_plain_fallback(self):
        expected=(DIAG/'reclaimed-init').read_bytes()
        protected=mint_bitlocker.reclaimed()
        self.assertIn(b'= bitlocker ]',protected)
        self.assertEqual(protected.replace(b'= bitlocker ]',b'= ntfs ]'),expected)
        code=(DIAG/'mint-bitlocker').read_text()
        for component in ('secure-mint','session-nvidia','protected-tpm','pcr-runtime'):
            self.assertIn('[ -f /'+component+' ]',code.split('. /protected-host')[0])
        startup=(DIAG/'internal-init').read_text()
        order=['check_secure_pair;', '    mint_unlock\n','/bin/ntfs-3g.probe --readonly',
               'then check_mint_request;', '/bin/e2fsck -fn', 'gpu_prepare\n','    mint_reopen\n',
               '/bin/ntfs-3g.probe --readwrite', 'then consume_mint_request;']
        positions=[startup.index(step) for step in order]
        self.assertEqual(positions,sorted(positions))
        self.assertLess(code.index('publish_credential'),code.index('open_host rw'))
        self.assertLess(code.index('open_host rw'),code.index('>"$dir/encrypted-device"'))
        for path in (DIAG/'mint-bitlocker',ROOT/'research/bitlocker/mint-roundtrip-init'):
            subprocess.run(['sh','-n',path],check=True)

    def test_preview_excludes_writers_and_checks_incident(self):
        report='stop09-11111111-2222-3333-4444-555555555555.txt'
        for invalid in ('','../'+report,report+'\n',report+'*','stop09-old.txt'):
            with self.assertRaises(ValueError):
                mint.preview_profile(self.root,invalid)
        (self.root/'secure-mint').write_text((DIAG/'mint-secure').read_text())
        (self.root/'bin').mkdir()
        writers=('shutdown','capacity','check.pyz','bin/resize2fs','mint-build','unsplit-check.timer')
        for name in writers:
            (self.root/name).touch()
        mint.preview_profile(self.root,report)
        self.assertFalse(any((self.root/f).exists() for f in writers+('secure-mint',)))
        source=(self.root/'init').read_text()
        self.assertLess(source.index('/bin/trial-clock "$lower"'),source.index('-t overlay'))
        self.assertNotIn('--setrw',source)
        checks=source[source.index('for f in "$dest/active09"'):source.index('step "Checking Mint read-only"')]
        script='dest=store;token=t;new_uuid=i;img=store/mint.ext4;stop() { exit 8; }\n'+checks.replace(
            '/preview-incident','./preview-incident').replace('/bin/cmp','cmp')
        store=self.root/'store'
        store.mkdir()
        (store/'complete').write_text('t\n')
        (store/'closed').write_text('i\n')
        (store/'mint.ext4').touch()
        def check(expected):
            result=subprocess.run(['sh','-ec',script],cwd=self.root)
            self.assertEqual(result.returncode==0,expected)
        check(False)
        (store/report).write_text('unmount child filesystem (exit 32)\n')
        check(True)
        for f in ('active09','mint-request','switch','restart.req','stop09-other.txt'):
            (store/f).touch()
            check(False)
            (store/f).unlink()
        (store/report).write_text('unmount child filesystem (exit 39)\n')
        check(False)
        (store/report).unlink()
        (store/report).symlink_to('closed')
        check(False)

    def test_canonical_requires_pinned_package_and_preview(self):
        pkg = self.root/'untrusted.deb'
        pkg.write_bytes(b'not an approved driver')
        with self.assertRaisesRegex(ValueError,'Unsupported kernel'):
            mint.mint_modules.install(self.root,pkg,'wrong')
        with self.assertRaisesRegex(ValueError,'Unapproved test component'):
            mint.mint_modules.install(self.root,pkg,mint.RELEASE)
        with patch.object(mint.os,'geteuid',return_value=1000), self.assertRaisesRegex(ValueError,'read-only preview'):
            mint.build(pkg,'0'*64,'1'*32,'2'*32,pkg,pkg,pkg,'0'*64,self.root/'kit',preview_modules=pkg)

    def test_canonical_verifies_driver_and_policy_on_repack(self):
        drivers = mint.mint_modules
        staged = self.root/'canonical'
        staged.mkdir()
        (staged/'SHA256SUMS').write_bytes(drivers.MANIFEST)
        for name,sha in drivers.MODULES.items():
            (staged/name).write_text(sha)
        def validate():
            drivers.validate(self.root,mint.RELEASE,DIAG,lambda path:path.read_text())
        scripts = drivers.scripts(DIAG,True)
        for name,contents in scripts.items():
            (self.root/name).write_bytes(contents)
        validate()
        self.assertIn(b'sig_enforce',scripts['preview-security'])
        self.assertIn(b'Kernel is locked down from EFI Secure Boot',scripts['preview-security'])
        self.assertIn(b'sha256sum -c',scripts['preview-security'])
        self.assertNotIn(b'bound-driver',scripts['preview-security'])
        self.assertIn(b'bound-driver',drivers.scripts(DIAG,False)['preview-security'])
        self.assertLess(scripts['init'].index(b'. /preview-nvidia'),scripts['init'].index(b'switch_root'))
        for path in [*(self.root/name for name in scripts),*staged.iterdir()]:
            original=path.read_bytes()
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                validate()
            path.write_bytes(original)
        (staged/'nvidia.ko').unlink()
        (staged/'nvidia.ko').symlink_to(staged/'nvidia-drm.ko')
        with self.assertRaises(ValueError):
            validate()

    def test_signed_session_is_distinct_from_preview_and_kernel_updates(self):
        package=self.root/'modules.deb'
        with patch.object(mint.os,'geteuid',return_value=1000):
            for conflict in ({'preview_incident':'none'},{'kernel_set':self.root},{'signing_key':package}):
                with self.assertRaisesRegex(ValueError,'separate signing identity'):
                    mint.build(package,'0'*64,'1'*32,'2'*32,package,package,package,'0'*64,
                               self.root/'kit',session_modules=package,**conflict)
        for report in ('none','../stop09-test.txt','stop09-'+('a'*32)+'.txt','stop09-bad.txt\n'):
            with self.assertRaisesRegex(ValueError,'reviewed shutdown'):
                mint_package.package_session(self.root,'0'*64,self.root/'kit',report)
        report='stop09-11111111-2222-3333-4444-555555555555.txt'
        for pin in ('','0'*63,'A'*64,'0'*64+'\n','../closed'):
            with self.assertRaisesRegex(ValueError,'independently reviewed'):
                mint_package.package_session(self.root,'0'*64,self.root/'kit',report,pin)

    def test_side_by_side_staging_requires_a_separate_pin(self):
        source='a'*32+':'+'b'*64
        args=(self.root,'0'*64,self.root/'kit','stop09-11111111-2222-3333-4444-555555555555.txt')
        for invalid in ('','0'*32+':'+'b'*64,source[1:],source.upper(),source+'\n','../'+source):
            with self.assertRaisesRegex(ValueError,'distinct prior build'):
                mint_package.package_session(*args,stage_from=invalid)
        with self.assertRaisesRegex(ValueError,'distinct prior build'):
            mint_package.package_session(*args,reviewed_return='b'*64,stage_from=source)
        with patch.object(mint_package,'_package_asus') as pack:
            mint_package.package_session(*args,stage_from=source)
            pack.assert_called_once_with(*args,None,source)

    def test_signed_session_checks_manifest_before_writes_and_preserves_modules(self):
        drivers=mint.mint_modules
        staged=self.root/'canonical'
        staged.mkdir()
        (staged/'SHA256SUMS').write_bytes(drivers.MANIFEST)
        (self.root/'mint-build').write_text('a'*32+'\n')
        files=drivers.scripts(DIAG,True,session=True)
        for name,data in files.items():
            (self.root/name).write_bytes(data)
        def validate():
            drivers.validate(self.root,mint.RELEASE,DIAG,mint.digest,session=True)
        validate()
        with self.assertRaisesRegex(ValueError,'profile in a preview'):
            drivers.validate(self.root,mint.RELEASE,DIAG,mint.digest)
        init=files['init']
        self.assertLess(init.index(b'gpu_prepare'),init.index(b'consume_mint_request'))
        self.assertLess(init.index(b'consume_mint_request'),init.index(b'gpu_attach'))
        for check in (b'sig_enforce',b'Kernel is locked down from EFI Secure Boot',b'check_mint_request'):
            self.assertIn(check,files['secure-mint'])
        self.assertNotIn(b'cat /bound-driver',files['secure-mint'])
        for check in (b'/newroot ext4 ro,',b'sha256sum -c /canonical/SHA256SUMS',b'remount,bind,ro'):
            self.assertIn(check,files['session-nvidia'])
        for path in [*(self.root/name for name in files),staged/'SHA256SUMS']:
            data=path.read_bytes()
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                validate()
            path.write_bytes(data)
        for path in (staged/'nvidia.ko',self.root/'preview-incident',self.root/'migrate'):
            path.touch()
            with self.assertRaises(ValueError):
                validate()
            path.unlink()

    def test_preview_failed_moves_return_to_windows(self):
        # Simulate all mounts and substitute a local stub for the reboot tool.
        source=mint.transfer_script(True).replace('/root','./root').replace('/preview/busybox','./stub')
        source=source.replace('[ -c ./root/dev/console ]','[ -c /dev/null ]')
        stub=self.root/'stub'
        stub.write_text('#!/bin/sh\n[ "$1 $2" != "reboot -f" ] || echo RESTART\nexit 0\n')
        stub.chmod(0o755)
        helper=self.root/'run-init'
        helper.write_text('#!/bin/sh\nexit 0\n')
        helper.chmod(0o755)
        fake="""
PATH=$PWD
init=/sbin/init
rootmnt=./root
grep() { return 0; }
mount() { [ "$4" != "$FAIL" ]; }
transfer_mint || hold_mint
finish_mint || hold_mint
"""
        script=source.replace('while :; do ./stub sleep 60; done','exit 29')+fake
        for failure in ('/run','/sys','/proc','ok'):
            r=subprocess.run(['/bin/sh','-c',script],env=dict(FAIL=failure),timeout=2,
                             cwd=self.root,stdout=subprocess.PIPE)
            self.assertEqual(r.returncode,0 if failure=='ok' else 29)
            self.assertEqual(b'RESTART' in r.stdout,failure!='ok')
            self.assertNotIn(b'Storage still open',r.stdout)

    def test_mount_handoff(self):
        # No path in this harness can run the host mount command.
        source = (DIAG/'mint-transfer').read_text().replace('/root','./root')
        source = source.replace('[ -c ./root/dev/console ]','[ -c /dev/null ]')
        shutdown = self.root/'root/run/initramfs/shutdown'
        shutdown.parent.mkdir(parents=True)
        shutdown.touch(mode=0o755)
        helper = self.root/'run-init'
        helper.write_text('#!/bin/sh\n[ "$1 $2 $3" = "-n ./root /sbin/init" ] && [ "$FAIL" != init ]\n')
        helper.chmod(0o755)
        fake = """
PATH=$PWD
init=$1
rootmnt=./root
grep() { [ "$FAIL" != grep ]; }
mount() { [ "$4" != "$FAIL" ]; }
transfer_mint || exit 12
finish_mint || exit 13
"""
        def check(reason,init='/sbin/init'):
            return subprocess.run(['/bin/sh','-c',source+fake,'test',init],cwd=self.root,
                                  env=dict(FAIL=reason)).returncode
        self.assertEqual(check('ok'),0)
        self.assertEqual(check('ok','/bin/sh'),12)
        for reason in ('init','/run','grep'):
            self.assertEqual(check(reason),12)
        for reason in ('/proc','/sys'):
            self.assertEqual(check(reason),13)
        shutdown.unlink()
        self.assertEqual(check('ok'),12)
