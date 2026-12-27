"""Nonprivileged checks for the isolated boot labs. No firmware or disks."""
import functools
import hashlib
import operator
import os
from pathlib import Path
import subprocess
import shutil
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

if os.name == 'posix':
    with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'installer/iso'), *sys.path]):
        import measured_lab
        import owner_lab
        import protected_boot
        import protected_lab
        import power_lab
        import secure_boot_lab
        import sign_profile
        import boot_profile


def empty_hive(path):
    # Minimal REGF header, one bin, a root node and an empty security record.
    b = bytearray(8192)
    struct.pack_into('<4s11I', b, 0, b'regf', 1, 1, 0, 0, 1, 5, 0, 1, 32, 4096, 1)
    struct.pack_into('<I', b, 508, functools.reduce(operator.xor, struct.unpack_from('<127I', b)))
    struct.pack_into('<4sII', b, 4096, b'hbin', 0, 4096)
    root = 4096 + 32
    struct.pack_into('<i2sH', b, root, -88, b'nk', 0x2c)
    for offset in (20, 32, 36, 44, 52):
        struct.pack_into('<I', b, root + offset, 0xffffffff)
    struct.pack_into('<I', b, root + 48, 120)
    struct.pack_into('<H', b, root + 76, 4)
    b[root + 80:root + 84] = b'Root'
    struct.pack_into('<i2sH4I', b, root + 88, -48, b'sk', 0, 120, 120, 1, 20)
    struct.pack_into('<I', b, root + 136, 4096 - 32 - 136)
    path.write_bytes(b)


def registry(directory, closed, pending=False, *, utc=1, bias=0, servicing=None):
    empty_hive(directory/'blank')
    def hive(name, commands):
        subprocess.run(['hivexsh', '-w', 'blank'], input=commands + 'commit ' + name + '\n',
                       cwd=directory, text=True, check=True)
    ticks = ','.join(f'{v:02x}' for v in struct.pack('<Q', closed))
    values = [(k,v) for k,v in (('RealTimeIsUniversal',utc),('ActiveTimeBias',bias)) if v is not None]
    zone = ('setval '+str(len(values))+'\n'+''.join(
        k+'\nhex:4:'+','.join(f'{b:02x}' for b in struct.pack('<i',v))+'\n' for k,v in values)) if values else ''
    hive('SYSTEM', 'add Select\ncd Select\nsetval 1\nCurrent\ndword:1\ncd ..\n'
         'add ControlSet001\ncd ControlSet001\nadd Control\ncd Control\n'
         'add TimeZoneInformation\ncd TimeZoneInformation\n'+zone+'cd ..\nadd Windows\ncd Windows\n'
         'setval 1\nShutdownTime\nhex:3:' + ticks + '\n')
    hive('SOFTWARE', 'add Microsoft\ncd Microsoft\nadd Windows\ncd Windows\n'
         'add CurrentVersion\ncd CurrentVersion\nadd Component Based Servicing\n'
         + ('cd Component Based Servicing\nadd '+servicing+'\ncd ..\n' if servicing else '')
         + 'add WindowsUpdate\ncd WindowsUpdate\nadd Auto Update\ncd Auto Update\n'
         + ('add RebootRequired\n' if pending else ''))


@unittest.skipUnless(os.name == 'posix', 'Linux lab tools')
class BootSafety(unittest.TestCase):
    def test_reviewed_profile_inputs(self):
        host = '10000000-1111-2222-3333-444444444444'
        esp = '20000000-1111-2222-3333-444444444444'
        image = '30000000-1111-2222-3333-444444444444'
        protector = '40000000-1111-2222-3333-444444444444'
        kind = 'recovery-'+protector.replace('-','')
        digest = hashlib.sha256(b'fixture').hexdigest()
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)
            for name in ('kernel','ramdisk'):
                (source/name).write_bytes(b'fixture')
            manifest = ('unsplit-native-1\n'+image+'\n6.12-1\nTrusted Linux\n16\n'+
                        (digest+'\n')*4).encode()
            (source/'manifest').write_bytes(manifest)
            hashed = hashlib.sha256(manifest).hexdigest()

            def read(mode, external=None, recovery=None, expected=None):
                request = ('Native-Switch-1\n'+host+'\n'+esp+'\n'+mode+'\n'+hashed+'\n').encode()
                (source/'request').write_bytes(request)
                with tempfile.TemporaryDirectory() as work:
                    return sign_profile.inputs(source, Path(work), expected or hashlib.sha256(request).hexdigest(),
                                               external, recovery)

            self.assertEqual(read('menu')[1:],(host,esp,hashed[:32]))
            self.assertEqual(read('plain')[1:],(host,esp,None))
            self.assertEqual(read('tpm','F00D-BA12')[1:],(host,esp,None))
            self.assertEqual(read(kind,None,protector)[1:],(host,esp,None))
            for values in [('menu','1111-2222'),('tpm',),('tpm','0000-0000'),('tpm','bad'),
                           (kind,), (kind,None,host), (kind,'1111-2222',protector),
                           ('plain',None,None,'0'*64), ('menu',None,protector)]:
                with self.assertRaises(ValueError):
                    read(*values)
            (source/'kernel').write_bytes(b'different')
            with self.assertRaises(ValueError):
                read('plain')
            (source/'kernel').unlink()
            (source/'kernel').symlink_to('ramdisk')
            with self.assertRaises(ValueError):
                read('menu')

    def test_signed_profile_driver_policy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root/'protected-host'
            shutil.copyfile(Path(protected_boot.__file__).with_name('protected-host'),path)
            args = secure_boot_lab.command_line('10000000-1111-2222-3333-444444444444',serial=False)
            signed = protected_boot.driver_policy(root,args)
            self.assertNotIn('efi=noruntime',signed.split())
            self.assertIn('module.sig_enforce=1',signed.split())
            self.assertIn('efivarfs -o ro,nosuid,nodev,noexec',path.read_text())
            self.assertTrue((root/'pcr-runtime').is_file())
            with self.assertRaises(ValueError):
                protected_boot.driver_policy(root,signed)

    def test_profile_export_is_canonical_and_exclusive(self):
        with tempfile.TemporaryDirectory() as temp:
            dest=Path(temp)/'output.usboot'
            digest=boot_profile.write_profile(dest,{'pair':b'b','menu.efi':b'a'})
            data=dest.read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
            self.assertTrue(data.startswith(b'Unsplit-Boot-1\n\x02\x08menu.efi'))
            self.assertEqual(dest.stat().st_mode&0o077,0)
            with self.assertRaises(FileExistsError):
                boot_profile.write_profile(dest,{'pair':b'c'})
            self.assertEqual(dest.read_bytes(),data)
            for key in ['../name','nested/path','a..b']:
                with self.assertRaises(ValueError):
                    boot_profile.write_profile(Path(temp)/'bad.usboot',{key:b'no'})

    @unittest.skipUnless(shutil.which('hivexsh'), 'requires libhivex-bin and libhivex-dev')
    def test_offline_restart_request_and_registry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            exe = root/'restart-check'
            src = Path(__file__).resolve().parents[1]/'installer/iso/restart-check.c'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', src, '-lhivex', '-o', exe], check=True)
            part = '673cf356-7228-4bff-8d31-7681055136de'
            token = 'f2000000123412341234123456789abc'
            config = root/'Windows/System32/config'
            config.mkdir(parents=True)
            request = root/('UnsplitOS-' + token)/'restart.req'
            request.parent.mkdir()
            ticks = 10000000
            now = (int(time.time()) + 11644473600) * ticks

            def check(ok=False, target=part, repeat=None):
                cmd = [exe, root, target, token]
                if repeat is not None:
                    cmd.append('--repeat')
                result = subprocess.run(cmd, input=repeat, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
                return result.stdout

            def issue(t, policy='U+000'):
                data = f'Unsplit-2 {part} {token} {t:018d} {"a"*32} 0100 {policy}\n'
                request.write_text(data, encoding='ascii')
                (request.parent/'switch').write_text(data, encoding='ascii')

            registry(config, now)
            check()  # missing or consumed
            issue(now - ticks)
            proof = check(True)
            check(True, repeat=proof)
            check(repeat=b'')
            check(repeat=proof+b'X')
            issue(now - 2*ticks)
            check(repeat=proof)
            issue(now - ticks)
            (request.parent/'switch').write_bytes(b'bad')
            check()
            issue(now - ticks)
            check(target=part[::-1])
            issue(now)
            check()  # shutdown must follow the request
            issue(now - 301*ticks)
            check()
            issue(now - 501*ticks)
            registry(config, now - 500*ticks)
            check()
            for bias in (-480, 330):
                # An already-UTC clock must never get a second chance at local time.
                stale = now+bias*60*ticks
                registry(config, stale, utc=1, bias=bias)
                issue(stale-ticks)
                check()
                # Simulate a local RTC reading at the same raw time.
                policy = f'L{bias:+04d}'
                for mode in (0, None):
                    registry(config, stale, utc=mode, bias=bias)
                    issue(stale-ticks,policy)
                    proof = check(True)
                    check(True, repeat=proof)
                    registry(config, stale, utc=mode, bias=bias+60)
                    check()  # DST transition between issue and shutdown
                    check(repeat=proof)
                registry(config, now, utc=0, bias=bias)
                issue(now-ticks,policy)
                check()  # no raw UTC fallback
            for utc,bias in [(None,None),(0,900),(2,0)]:
                registry(config, now, utc=utc, bias=bias)
                issue(now-ticks,'L+000')
                check()
            # Advance only the test binary's wall clock. A long fsck cannot
            # revalidate changed evidence or expire an already checked boot.
            registry(config, now)
            issue(now - ticks)
            proof = check(True)
            fake = root/'delayed.c'
            fake.write_text('#include <time.h>\ntime_t __wrap_time(time_t *t) { (void)t; return '+
                            str(now//ticks-11644473600+601)+'; }\n')
            subprocess.run(['cc', src, fake, '-Wl,--wrap=time', '-lhivex', '-o', exe], check=True)
            check()
            check(True,repeat=proof)
            registry(config,now+ticks)
            check(repeat=proof)
            subprocess.run(['cc', src, '-lhivex', '-o', exe], check=True)
            issue(now - ticks)
            registry(config, now, pending=True)
            check()
            registry(config, now)
            check(True)
            for name in ('SYSTEM', 'SOFTWARE'):
                with (config/name).open('r+b') as f:
                    f.seek(4)
                    f.write(b'BAD!')
                check()  # mismatched hive sequence numbers
                registry(config, now)
            request.rename(root/'other')
            request.symlink_to(root/'other')
            check()

    def test_protected_menu_has_fixed_efi_targets_and_locked_editor(self):
        esp = '673cf356-7228-4bff-8d31-7681055136de'
        image = 'f2000000-1234-1234-1234-123456789abc'
        menu = protected_lab.menu_source(esp, image, 'Debian GNU Linux 13 (trixie)')
        self.assertIn('set superusers=', menu)
        self.assertIn(esp, menu)
        self.assertIn('/EFI/Unsplit-'+image.replace('-', '')+'/linux.efi', menu)
        windows = menu.split('--id windows {', 1)[1].split('\n    }', 1)[0]
        self.assertIn('\n        reboot\n', windows)
        self.assertNotIn('bootmgfw.efi', menu)
        self.assertEqual(menu.count('chainloader '), 1)
        self.assertLess(menu.index('sha256sum --check (memdisk)'), menu.index('chainloader /EFI/Unsplit-'))
        for text in ('load_env', 'save_env', 'initrd ', 'configfile ', '@TITLE@', '@ESP@', '@TOKEN@'):
            self.assertNotIn(text, menu)
        for title in ('', 'Debian\n', 'a'*57, "Ubuntu' --id other {", '$root', 'test; boot'):
            with self.assertRaises(ValueError):
                protected_lab.menu_source(esp, image, title)
        for bad in (image, '0'*32, 'bad', esp+'\n'):
            with self.assertRaises(ValueError):
                protected_lab.menu_source(bad, image, 'Linux')
        with tempfile.TemporaryDirectory() as tmp, patch.object(protected_boot, 'overlay') as overlay:
            path = Path(tmp)
            (path/'manifest').write_text('test\n'+image+'\n')
            for invalid in (dict(esp=esp), dict(policy=path), dict(esp=image, policy=path)):
                with self.assertRaises(ValueError):
                    protected_boot.unsigned_image(path, path/'test.efi', esp, 'A123-1234', **invalid)
            overlay.assert_not_called()

    def test_signed_image_binds_partition_root_and_key_volume(self):
        part = '673cf356-7228-4bff-8d31-7681055136de'
        root = 'f2000000-1234-1234-1234-123456789abc'
        self.assertEqual(protected_boot.binding(part, root, 'A123-BF50'),
                         {'bound-part': part, 'bound-root': root.replace('-', ''),
                          'key-volume': 'a123-bf50'})
        self.assertEqual(protected_boot.binding(part, root)['key-volume'], 'none')
        for key in ('', 'none', '1234-1234\n', 'abc', '/dev/sdb', '0'*32):
            with self.assertRaises(ValueError):
                protected_boot.binding(part, root, key)
        for invalid in (part, '0'*32, '123', root+' extra'):
            with self.assertRaises(ValueError):
                protected_boot.binding(part, invalid)

    def test_restart_header_only_recognizes_inactive_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root/'candidate'
            src = Path(__file__).resolve().parents[1]/'diagnostic/trial-hibernation.c'
            subprocess.run([os.environ.get('CC','cc'), '-Wall', '-Wextra', '-Werror',
                            '-DUNSPLIT_RESTART', src, '-o', exe], check=True)
            def probe():
                return subprocess.run([exe, root], capture_output=True, timeout=5).returncode
            self.assertEqual(probe(), 0)
            hiber = root/'hiberfil.sys'
            # A fresh Windows 11 evaluation guest had this unexpected REGF
            # prefix even after a restart. A clean NTFS flag cannot clear it.
            for data, rc in [(bytes(4096),0), (b'WAKE',0), (b'hibR',1), (b'HIBR',1),
                             (b'regf\x01\x00\x00\x00',1),
                             (b'wake',1), (bytes(4095)+b'X',1), (b'unrecognized',1)]:
                with hiber.open('wb') as f:
                    f.write(data)
                    f.truncate(32<<20)
                self.assertEqual(probe(), rc)
            hiber.write_bytes(b'WAKE')
            self.assertEqual(probe(), 1)
            hiber.unlink()
            hiber.symlink_to(exe)
            self.assertEqual(probe(), 1)
            hiber.unlink()
            other = root/'HIBERFIL.SYS'
            for f in (hiber, other):
                with f.open('wb') as h:
                    h.truncate(32<<20)
            self.assertEqual(probe(), 1)
            hiber.unlink()
            os.link(other, root/'copy')
            self.assertEqual(probe(), 1)

    def test_manifest_digest_and_converted_content(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(secure_boot_lab, 'GIB', 1):
            root = Path(tmp)
            fields = ['unsplit-native-1', '673cf356-7228-4bff-8d31-7681055136de', '6.12.1',
                      'Test', '16', '0' * 64]
            for name in ('kernel', 'ramdisk', 'system.raw'):
                (root / name).write_bytes(bytes(16))
                fields.append(hashlib.sha256(bytes(16)).hexdigest())
            data = '\n'.join(fields).encode()
            (root / 'manifest').write_bytes(data)
            expected = hashlib.sha256(data).hexdigest()
            self.assertEqual(secure_boot_lab.check_conversion(root, expected), ('6.12.1', 16))
            with self.assertRaises(ValueError):
                secure_boot_lab.check_conversion(root, '0' * 64)
            (root / 'ramdisk').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                secure_boot_lab.check_conversion(root, expected)

    def test_protected_kit_stops_before_signing_unapproved_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(os, 'geteuid', return_value=1000), \
                patch.object(protected_lab, 'check_conversion') as verify, \
                patch.object(protected_lab, 'disposable_signer') as sign:
            root = Path(tmp)
            shim = root/'shim'
            shim.write_bytes(b'wrong loader')
            args = (root, 'f'*64, shim, '673cf356-7228-4bff-8d31-7681055136de', 'A123-BF50')
            with self.assertRaisesRegex(ValueError, 'Unapproved'):
                protected_lab.build(*args, root/'bad-shim')
            verify.assert_called_once_with(root, 'f'*64)
            self.assertEqual(list((root/'bad-shim').iterdir()), [])
            verify.side_effect = ValueError('Changed conversion')
            with self.assertRaisesRegex(ValueError, 'Changed conversion'):
                protected_lab.build(*args, root/'bad-conversion')
            self.assertFalse((root/'bad-conversion').exists())
            sign.assert_not_called()

    def test_owner_kit_rejects_unpaired_manager_before_signing(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(owner_lab, 'check_conversion'), \
                patch.object(owner_lab, 'sign') as sign, patch.object(owner_lab, 'unsigned_image') as uki:
            root = Path(tmp)
            work = root/'work'
            work.mkdir()
            shim, manager = root/'shim', root/'manager'
            shim.write_bytes(b'shim')
            manager.write_bytes(b'unrelated manager')
            with patch.object(owner_lab, 'SHIM', hashlib.sha256(b'shim').hexdigest()), \
                    self.assertRaisesRegex(ValueError, 'Unapproved'):
                owner_lab.prepare(work, root, '0'*64, shim, manager, 'ignored', 'ignored')
            uki.assert_not_called()
            sign.assert_not_called()

    def test_owner_lab_only_imports_pending_requests(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, 'run') as write:
            for action, name in [('enroll', 'MokList'), ('remove', 'MokNew'), ('enroll', 'MokSB')]:
                with patch.object(subprocess, 'check_output', return_value=f'code\n{name} 1234\nMokAuth 1234\n'), \
                        self.assertRaisesRegex(RuntimeError, 'Unexpected firmware'):
                    owner_lab.request(Path(tmp), action)
            write.assert_not_called()

    def test_protected_boot_inputs_are_regular_and_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'input'
            source.write_bytes(b'fixture')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            (root/'link').symlink_to(source)
            for name, limit in [('input', 6), ('link', 7), ('missing', 7)]:
                with self.assertRaises(ValueError):
                    protected_lab.pin(root/name, root/'copy', digest, limit)
            protected_lab.pin(source, root/'copy', digest, 7)
            self.assertEqual((root/'copy').read_bytes(), source.read_bytes())

    def test_read_only_isolation_and_kernel_arguments(self):
        args = secure_boot_lab.secure_machine(readonly=True)
        self.assertIn('file=disk.raw,format=raw,if=none,id=os,readonly=on', args)
        self.assertIn('q35,accel=kvm,smm=on', args)
        self.assertEqual(args[args.index('-nic') + 1], 'none')
        line = secure_boot_lab.command_line('673cf356-7228-4bff-8d31-7681055136de')
        for item in ('noresume', 'efi=noruntime', 'console=ttyS0'):
            self.assertIn(item, line.split())
        self.assertFalse({'quiet', 'splash'} & set(line.split()))
        graphical = secure_boot_lab.command_line('673cf356-7228-4bff-8d31-7681055136de', serial=False)
        self.assertEqual(graphical.split().count('splash'), 1)
        self.assertEqual(graphical.split().count('quiet'), 1)
        self.assertEqual(graphical.replace(' quiet splash ', ' ').replace('console=tty0', 'console=ttyS0'), line)
        with self.assertRaises(ValueError):
            secure_boot_lab.command_line('bad console=tty0')

    def test_boot_log_must_match_the_test(self):
        prefix = 'secureboot: Secure boot enabled\nKernel is locked down from EFI Secure Boot\n'
        end = 'reboot: Power down\n'
        approved = 'PASS enroll correct dummy token\nPASS late request refused\n'
        other = 'PASS independent policy refused\n'
        measured_lab.verify_result('enroll', prefix + approved + end)
        measured_lab.verify_result('other', prefix + other + end)
        for report in (approved + end, prefix + approved, prefix + 'FAIL-TPM\n' + approved + end,
                       prefix + other + end, prefix + approved.splitlines()[0] + '\n' + end):
            with self.assertRaises(RuntimeError):
                measured_lab.verify_result('enroll', report)
        with self.assertRaises(RuntimeError):
            measured_lab.verify_result('other', prefix + approved + other + end)
        with self.assertRaises(RuntimeError):
            measured_lab.verify_result('upgrade', prefix + approved + end)

    def test_probe_success_alone_does_not_classify_a_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            volume = Path(tmp) / 'sample'
            volume.write_bytes(b'unchanged')
            for flags, code, page, candidate in [
                    (b'0x0000', 0, bytes(4096), True),
                    (b'0x0001', 0, bytes(4096), False),
                    (b'0x0000', 14, bytes(4096), False),
                    (b'0x0000', 0, bytes(4095), False),
                    (b'0x0000', 0, bytes(4095) + b'x', False)]:
                with patch.object(subprocess, 'check_output', side_effect=[b'Volume Flags: ' + flags, page]), \
                     patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], code)):
                    self.assertEqual(power_lab.compare(volume, True)[-1], candidate)
            with patch.object(subprocess, 'check_output', side_effect=OSError()), self.assertRaises(OSError):
                power_lab.compare(volume, False)
