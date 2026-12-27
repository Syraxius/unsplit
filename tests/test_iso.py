"""Storage, process and qualification boundaries of the ISO installer."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from installer.iso import snapshot, export_trial, build_guest
if os.name == 'posix':
    from installer.iso import vm

BASE = Path(__file__).resolve().parents[1]/'installer/iso'


@unittest.skipUnless(os.name == 'posix', 'WSL guest launcher')
class VmTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.media=self.root/'fake,format=qcow2.iso'
        self.media.write_bytes(b'X' * 1024**2)
        self.digest=hashlib.sha256(self.media.read_bytes()).hexdigest()

    def test_windows_launcher_separates_inventory_records(self):
        import io
        with patch.object(vm, 'list_vms', return_value=['a','b']) as entries, \
             patch('sys.stdout',new_callable=io.StringIO) as out:
            vm.windows_main(['--inventory'])
            entries.assert_called_once_with(with_digest=True)
            self.assertEqual(out.getvalue(), 'a\nb\n')

    def test_windows_launcher_rejects_qualification_commands(self):
        for command in ('--guest','--list','--copy','--self-test'):
            with self.subTest(command=command), self.assertRaisesRegex(SystemExit,'Invalid installation request'):
                vm.windows_main([command])

    def test_windows_launcher_keeps_actionable_errors_and_hides_private_paths(self):
        for error,text in ((OSError(28,'no space','/home/private'),'Free space'),
                           (PermissionError('/home/private'),'Check Ubuntu'),
                           (ValueError('Free 20 more GiB before installation.'),'Free 20'),
                           (subprocess.TimeoutExpired(['private'],10),'timed out')):
            with patch.object(vm,'probe',side_effect=error), self.assertRaises(SystemExit) as failure:
                vm.windows_main(['--probe'])
            self.assertIn(text,str(failure.exception))
            self.assertNotIn('private',str(failure.exception))

    def test_kvm_status_only_requests_access_for_permission_errors(self):
        with patch.object(vm.os,'geteuid',return_value=1000):
            for error,expected in [(PermissionError(),'denied'),(FileNotFoundError(),'missing'),
                                   (ValueError(),'missing'),(None,'ok')]:
                with patch.object(vm,'kvm_check',side_effect=error):
                    self.assertEqual(vm.kvm_status(),expected)
        with patch.object(vm.os,'geteuid',return_value=0):
            self.assertEqual(vm.probe(),'root 0 0 0 -1')
            self.assertEqual(vm.kvm_status(),'root')

    def test_readiness_reports_partial_dependencies_without_starting_a_guest(self):
        with patch.object(vm.os,'geteuid',return_value=1000), \
             patch.object(vm,'OVMF',self.root), patch.object(vm,'kvm_status',return_value='denied'), \
             patch.object(vm,'graphical_preflight',side_effect=ValueError()), \
             patch.object(vm.shutil,'disk_usage',side_effect=OSError()), \
             patch.object(vm.subprocess,'run',return_value=subprocess.CompletedProcess([],0,stdout=b'gtk\nsdl\n')) as proc:
            self.assertEqual(vm.probe(),'denied 1 0 0 -1')
            self.assertEqual(proc.call_args.args[0],[vm.QEMU,'-display','help'])
            (self.root/'OVMF_CODE_4M.fd').touch()
            (self.root/'OVMF_VARS_4M.fd').touch()
            proc.side_effect=FileNotFoundError()
            self.assertEqual(vm.probe(),'denied 0 0 1 -1')

    def test_library_only_reads_private_receipts(self):
        with patch.object(Path, 'home', return_value=self.root):
            self.assertEqual(vm.list_vms(),[])
            parent=self.root/'Unsplit'
            parent.mkdir(mode=0o700)
            record=dict(iso='optical.iso',mode='isolated',capacity_gib=32,sha256=self.digest)
            def receipt(name,**updates):
                folder=parent/name
                folder.mkdir(mode=0o700)
                (folder/'receipt.json').write_text(json.dumps(dict(record,**updates)))
                return folder
            original=receipt('vm-abcdefgh')
            receipt('vm-abc12345',display='Debian 13')
            receipt('vm-abcdefghZZ')
            receipt('vm-zzzzzzzz',mode='offline-qualification')
            receipt('vm-injected',display='Mint\nvm-abcdef99\t16\tFake')
            receipt('vm-readable').chmod(0o755)
            receipt('vm-badcount',capacity_gib=True)
            (parent/'vm-symlink1').symlink_to(original)
            link=parent/'vm-symlink2'
            link.mkdir(mode=0o700)
            (link/'receipt.json').symlink_to(original/'receipt.json')
            self.assertEqual(vm.list_vms(),['vm-abc12345\t32\tDebian 13',
                'vm-abcdefgh\t32\tLinux','vm-injected\t32\tLinux'])
            parent.chmod(0o755)
            with self.assertRaises(ValueError):
                vm.list_vms()

    def test_reopen_never_combines_an_iso_with_a_saved_disk(self):
        cmd=vm.command(None,saved=(4,5,6,7))
        self.assertNotIn('cdrom',' '.join(cmd))
        self.assertNotIn('system.raw',' '.join(cmd))
        self.assertIn('fd=4,set=2',cmd)
        self.assertIn('fd=6,set=2',cmd)
        self.assertIn('fd=5,set=3',cmd)
        self.assertIn('fd=7,set=3',cmd)
        for fd,deploy in [(8,False),(None,True)]:
            with self.assertRaises(ValueError):
                vm.command(fd,saved=(4,5,6,7),deploy=deploy)
        for name in ('vm-../other','../vm-12345678','vm-abcdefgh --help','/dev/sda','vm-12345678/'):
            with self.assertRaises(ValueError):
                vm.resume(name)

    def test_saved_file_rejects_links_and_wrong_types(self):
        (self.root/'link').symlink_to(self.media)
        (self.root/'copy').hardlink_to(self.media)
        os.mkfifo(self.root/'pipe')
        parent=os.open(self.root,os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close,parent)
        for name in ('link','copy','pipe'):
            with self.assertRaises((OSError,ValueError)):
                vm.saved_file(parent,name,True)

    def test_native_only_after_install(self):
        with patch.object(vm, 'preflight'), patch.object(vm.subprocess, 'run') as launch:
            with self.assertRaisesRegex(ValueError, 'natively'):
                vm.resume('vm-abcdefgh')
            launch.assert_not_called()

    def test_delete_source_requires_private_exact_inactive_receipt(self):
        parent=self.root/'Unsplit'
        parent.mkdir(mode=0o700)
        name='vm-abcdefgh'
        directory=parent/name
        directory.mkdir(mode=0o700)
        raw=json.dumps(dict(mode='isolated',iso='optical.iso',sha256=self.digest,
                            capacity_gib=16,display='Debian 13')).encode()
        digest=hashlib.sha256(raw).hexdigest()
        (directory/'receipt.json').write_bytes(raw)
        (directory/'system.raw').write_bytes(bytes(16*4096))
        (directory/'console.log').touch()
        (directory/'uefi.fd').touch()
        with patch.object(vm.Path,'home',return_value=self.root),patch.object(vm,'GIB',4096):
            self.assertEqual(vm.list_vms(with_digest=True),[name+'\t16\tDebian 13\t'+digest])
            for invalid,sha in [('../'+name,digest),(name,'0'*64),(name,'')]:
                with self.assertRaises(ValueError):
                    vm.delete_source(invalid,sha)
            (directory/'other').touch()
            with self.assertRaises(ValueError):
                vm.delete_source(name,digest)
            (directory/'other').unlink()
            (directory/'console.log').unlink()
            (directory/'console.log').symlink_to(self.media)
            with self.assertRaises(OSError):
                vm.delete_source(name,digest)
            (directory/'console.log').unlink()
            (directory/'console.log').touch()
            with (directory/'system.raw').open('rb') as active:
                vm.fcntl.flock(active,vm.fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    vm.delete_source(name,digest)
            self.assertEqual(len(list(directory.iterdir())),4)
            self.assertEqual(vm.delete_source(name,digest),name)
            self.assertFalse(directory.exists())
            self.assertTrue(self.media.exists())

    def test_partition_import_rejects_untrusted_paths_and_sizes(self):
        with patch.object(vm, 'preflight') as start:
            for token,size in [('/dev/sda',16),('a'*32,129),('a'*31,32),('b'*32,15)]:
                with self.assertRaises(ValueError):
                    vm.stage_partition(token,self.root,self.digest,size)
            start.assert_not_called()

    def test_hash_and_type(self):
        with self.media.open('rb') as f:
            vm.validate(f,self.digest)
            with self.assertRaises(ValueError):
                vm.validate(f,'0'*64)
        with open(os.devnull,'rb') as f, self.assertRaises(ValueError):
            vm.validate(f,self.digest)
        self.media.write_bytes(b'tiny')
        with self.media.open('rb') as f, self.assertRaises(ValueError):
            vm.validate(f,self.digest)

    def test_user_owns_the_full_graphical_wizard(self):
        for args in (vm.command(8),vm.command(None,saved=(4,5,6,7))):
            self.assertIn('gtk,gl=off,zoom-to-fit=on',args)
            self.assertIn('usb-tablet',args)
            self.assertIn('VGA',args)
            self.assertIn('qemu-xhci',args)
            for name in ('-kernel','-append','-initrd','-qmp','-vnc','-spice','-netdev'):
                self.assertNotIn(name,args)
            self.assertNotRegex(' '.join(args),r'preseed|autoinstall|kickstart|hostfwd|virtfs|usb-host')

    def test_native_rejects_user_controlled_destinations(self):
        for path in (r'D:\temp\UnsplitStage-',r'C:\..\UnsplitStage-',r'C:\temp\other-',r'C:\temp:/\UnsplitStage-'):
            with self.assertRaises(ValueError):
                vm.stage_path(base64.b64encode((path+'a'*32).encode()))

    def test_no_manifest_published_on_interrupted_stream(self):
        work=self.root/'stage'
        work.mkdir()
        def convert(disk,tmp,digest):
            for name in ('kernel','ramdisk','system.raw','manifest'):
                (tmp/name).write_bytes(b'hello')
            return self.digest
        with self.media.open('rb') as disk, patch.object(vm,'convert_native',side_effect=convert), \
                patch.object(vm.shutil,'disk_usage') as usage, \
                patch.object(vm.shutil,'copyfileobj',side_effect=OSError('interrupted')):
            usage.return_value.free=200*vm.GIB
            with self.assertRaisesRegex(OSError,'interrupted'):
                vm.stage_native(disk,self.root,work,self.digest)
            self.assertFalse((work/'manifest').exists())
            self.assertEqual(list(self.root.glob('convert-*')),[])
            self.assertEqual(vm.digest(disk),self.digest)
            with self.assertRaises(ValueError):
                vm.stage_native(disk,self.root,work,self.digest)

    def test_native_export_requires_consistent_values_and_closure(self):
        disk=self.root/'system.raw'
        with disk.open('xb') as f:
            f.truncate(vm.TAIL)
            f.seek(1024**2+514)
            f.write(b'HdrS')
            f.seek(64*1024**2)
            f.write(b'\x1f\x8b')
        uuid='4ebed16e-2df8-4e80-9d46-bbc66eb6ab03'
        log=self.root/'console.log'
        good='UNSPLIT-CLOSED '+uuid+'\nUNSPLIT-NATIVE-EXPORT '+uuid+' 6.12.0\n'
        header='UNSPLIT1 1048576 1048576 '+uuid+' 6.12.0 Debian Linux\n'
        for h,records in ((header,''),(header,good*2),(header,good+'UNSPLIT-FAIL copy\n'),
                          (header.replace('Debian','$(cmd)'),good),(header.replace('1048576','199999999'),good),
                          (header.replace('6.12.0','6.12.1'),good),(header,good.replace(uuid,uuid[::-1]))):
            with disk.open('r+b') as f:
                f.write(h.encode())
            log.write_text(records)
            with self.assertRaises(ValueError):
                vm.split_native(self.root,0,self.digest)
            self.assertEqual(disk.stat().st_size,vm.TAIL)
        self.assertFalse((self.root/'manifest').exists())

    def test_native_verification_needs_real_kernel_success(self):
        with patch.object(vm.subprocess,'run') as run:
            with self.assertRaisesRegex(ValueError,'installed kernel'):
                vm.verify_native(self.root,['id','release'])
            args=run.call_args.args[0]
            self.assertEqual(args[args.index('-nic')+1],'none')
            self.assertEqual(args.count('-drive'),1)
            self.assertIn('readonly=on',args[args.index('-drive')+1])
            self.assertFalse((self.root/'manifest').exists())

    def test_private_disk_only(self):
        for deploy, graphical in [(True,False),(False,False),(False,True)]:
            cmd=vm.command(8,deploy=deploy,graphical=graphical)
            drives=[cmd[i+1] for i,a in enumerate(cmd) if a=='-drive']
            self.assertEqual(cmd[cmd.index('-nic')+1],'none')
            self.assertIn('-no-user-config',cmd)
            self.assertIn('-nodefaults',cmd)
            self.assertIn('-no-reboot',cmd)
            self.assertIn('fd=8,set=1',cmd)
            self.assertIn('readonly=on',next(d for d in drives if '/dev/fdset/1' in d))
            self.assertTrue(all('format=raw' in d for d in drives))
            writable=[re.search(r'file=([^,]+)',d)[1] for d in drives if 'readonly=on' not in d]
            self.assertEqual(writable,['system.raw'] if deploy else ['system.raw','uefi.fd'])
            self.assertNotRegex(' '.join(cmd),r'hostfwd|usb-host|vfio|/dev/(sd|nvme)|virtfs|fsdev|/mnt/')
            self.assertIn('spawn=deny',cmd[cmd.index('-sandbox')+1])
            self.assertEqual('-qmp' in cmd,not graphical and not deploy)

    def test_offline_copy_has_one_new_target_and_read_only_source(self):
        args=vm.command(9,deploy=True,import_disk=True)
        drives=[args[i+1] for i,a in enumerate(args) if a=='-drive']
        self.assertEqual(len(drives),2)
        self.assertIn('file=system.raw,',drives[0])
        self.assertIn('file=/dev/fdset/1,format=raw,readonly=on',drives[1])
        self.assertIn('serial=UNSPLIT-SOURCE',' '.join(args))
        self.assertNotIn('cdrom',' '.join(args))
        self.assertEqual(args[args.index('-nic')+1],'none')
        for options in [dict(deploy=False),dict(deploy=True,saved=(1,2,3,4))]:
            with self.assertRaises(ValueError):
                vm.command(9,import_disk=True,**options)
        with self.assertRaises(ValueError):
            vm.command(None,deploy=True,import_disk=True)

    def test_windows_does_not_accept_absolute_component_or_path_traversal(self):
        with patch.object(vm,'preflight'),patch.object(vm,'graphical_preflight') as display:
            for path in [r'C:\..\file.iso',r'C:\/tmp/file.iso',r'C:\f:foo.iso',r'C:\\f.iso']:
                with self.assertRaisesRegex(ValueError,'local ISO'):
                    vm.windows(base64.b64encode(path.encode()).decode(),self.digest,16)
            display.assert_not_called()

    def test_imported_raw_disk_cannot_be_transferred(self):
        for mode in ['vm-copy-only','installed-vm-rehearsal','isolated']:
            (self.root/'receipt.json').write_text(json.dumps({'mode':mode}))
            with self.assertRaisesRegex(ValueError,'simulator'):
                export_trial.transfer(self.root,self.root/'system.raw')
        self.assertFalse((self.root/'system.raw').exists())

    def test_copy_unavailable_without_guest_and_no_display_needed(self):
        with patch.object(vm,'preflight'),patch.object(vm,'graphical_preflight') as display:
            with self.assertRaisesRegex(ValueError,'trusted copy guest'):
                vm.resume('vm-abcdefgh',prepare=True)
            display.assert_not_called()

    def test_failed_conversion_discards_only_new_scratch(self):
        bundled={'initrd':b'YQ==','vmlinuz':b'Yg=='}
        with (self.media.open('rb') as source,patch.object(vm,'COPY_GUEST',bundled),
              patch.object(vm,'target'),patch.object(vm.subprocess,'run') as proc):
            with self.assertRaisesRegex(ValueError,'Copy refused'):
                vm.convert_open(source,self.root)
            self.assertEqual(proc.call_args.kwargs['pass_fds'],(source.fileno(),))
            self.assertIn('readonly=on',' '.join(proc.call_args.args[0]))
            vm.validate(source,self.digest)
        self.assertEqual(list(self.root.iterdir()),[self.media])

    def test_efi_and_image_never_shared_with_converter(self):
        record=dict(mode='isolated',iso='optical.iso',capacity_gib=16,sha256=self.digest)
        parent=self.root/'Unsplit'
        parent.mkdir(mode=0o700)
        folder=parent/'vm-abcdefgh'
        folder.mkdir(mode=0o700)
        (folder/'receipt.json').write_text(json.dumps(record))
        (folder/'system.raw').write_bytes(bytes(16*4096))
        (folder/'uefi.fd').write_bytes(b'firmware')
        (self.root/'OVMF_VARS_4M.fd').write_bytes(b'template')
        with (patch.object(vm,'GIB',4096),patch.object(vm,'RESERVE',0),
              patch.object(vm,'preflight'),patch.object(vm,'COPY_GUEST',{}),
              patch.object(vm.Path,'home',return_value=self.root),patch.object(vm,'OVMF',self.root),
              patch.object(vm.shutil,'disk_usage') as usage,patch.object(vm,'convert_open') as convert):
            usage.return_value.free=1000000
            def check(source,parent):
                self.assertFalse(source.writable())
                self.assertEqual(source.read(),bytes(16*4096))
                self.assertEqual(parent,folder.parent)
            convert.side_effect=check
            vm.resume(folder.name,prepare=True)
            convert.assert_called_once()
        self.assertEqual((folder/'uefi.fd').read_bytes(),b'firmware')

    def test_native_retirement_matches_only_the_converted_setup_files(self):
        parent=self.root/'Unsplit'
        parent.mkdir(mode=0o700)
        folder=parent/'vm-abcdefgh'
        folder.mkdir(mode=0o700)
        record=dict(mode='isolated',iso='optical.iso',capacity_gib=16,sha256=self.digest)
        receipt=json.dumps(record).encode()
        expected=hashlib.sha256(receipt).hexdigest()
        (folder/'receipt.json').write_bytes(receipt)
        disk=folder/'system.raw'
        disk.write_bytes(bytes(16*4096))
        (folder/'uefi.fd').write_bytes(b'firmware')
        (self.root/'OVMF_VARS_4M.fd').write_bytes(b'template')
        with (patch.object(vm,'GIB',4096),patch.object(vm,'RESERVE',0),
              patch.object(vm,'preflight'),patch.object(vm,'COPY_GUEST',{}),
              patch.object(vm.Path,'home',return_value=self.root),patch.object(vm,'OVMF',self.root),
              patch.object(vm.shutil,'disk_usage') as usage,patch.object(vm,'stage_native') as stage):
            usage.return_value.free=1000000
            self.assertTrue(vm.list_vms(True)[0].endswith(expected))
            def prepare(digest=expected):
                return vm.prepare_installation(folder.name,self.root/'out',digest).split()
            with self.assertRaisesRegex(ValueError,'changed'):
                prepare('0'*64)
            stage.assert_not_called()
            stage.side_effect=ValueError('Interrupted')
            with self.assertRaisesRegex(ValueError,'Interrupted'):
                prepare()
            self.assertTrue(disk.exists())
            stage.side_effect=None
            stage.return_value='1'*64
            manifest,identity=prepare()
            self.assertEqual(manifest,stage.return_value)
            self.assertTrue(disk.exists())
            replacement=self.root/'replacement'
            replacement.write_bytes(b'x'*(16*4096))
            replacement.replace(disk)
            with self.assertRaisesRegex(ValueError,'changed'):
                vm.delete_source(folder.name,expected,identity)
            self.assertTrue(disk.exists())
            _,identity=prepare()
            with self.assertRaisesRegex(ValueError,'changed'):
                vm.delete_source(folder.name,'0'*64,identity)
            self.assertEqual(vm.delete_source(folder.name,expected,identity),folder.name)
            self.assertFalse(folder.exists())
            self.assertTrue(self.media.exists())

    def test_no_launch_for_untrusted_automatic_install_or_symlink(self):
        link=self.root/'link'
        link.symlink_to(self.media)
        with patch.object(vm,'preflight'),patch.object(vm.subprocess,'Popen') as proc:
            with self.assertRaises(ValueError):
                vm.launch(self.media,self.digest,self.root,20,guest=self.root)
            with self.assertRaises(OSError):
                vm.launch(link,self.digest,self.root,20)
            with self.assertRaises(ValueError):
                vm.launch(self.media,'0'*64,self.root,20)
            proc.assert_not_called()
            self.assertFalse(list(self.root.glob('vm-*')))

    def test_target_rejects_insufficient_space_size_or_existing_disk(self):
        with patch.object(vm.shutil,'disk_usage') as usage:
            usage.return_value.free=59*vm.GIB-1
            for gib in (15,16,129):
                with self.assertRaises(ValueError):
                    vm.target(self.root,gib)
            path=self.root/'system.raw'
            self.assertFalse(path.exists())
            path.write_bytes(b'keep')
            usage.return_value.free=512*vm.GIB
            with self.assertRaises(FileExistsError):
                vm.target(self.root,16)
            self.assertEqual(path.read_bytes(),b'keep')

    def test_display_absence_is_caught_before_disk_creation(self):
        with patch.object(vm.subprocess,'run',side_effect=subprocess.TimeoutExpired('gtk',12)):
            with self.assertRaisesRegex(ValueError,'WSLg'):
                vm.graphical_preflight()

    def test_root_refusal(self):
        with patch.object(vm.os,'geteuid',return_value=0), self.assertRaises(ValueError):
            vm.preflight()


class ProbeTests(unittest.TestCase):
    def test_writable_loop_root_accepts_findmnt_padding_only_in_report(self):
        start=b'UNSPLIT-ISO-PROBE 1\r\n'
        end=b'\r\nUNSPLIT-ISO-PROBE COMPLETE'
        for line in (b'/dev/loop0 ext4 rw,noatime', b'/dev/loop0 ext4   rw,errors=remount-ro'):
            self.assertTrue(snapshot.has_writable_loop_root(start+line+end))
            self.assertFalse(snapshot.has_writable_loop_root(line+b'\n'+start+end))
        for line in (b'/dev/loop0 ext4 ro,noatime', b'/dev/loop1 ext4 rw,noatime',
                     b'/dev/loop0 ntfs3 rw,noatime', b'/dev/loop0 ext4 rwfoo'):
            self.assertFalse(snapshot.has_writable_loop_root(start+line+end))

    def test_live_clock_requires_an_explicit_zone_and_does_not_override_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/'guest'
            for zone in ('', '/etc/localtime', '../Singapore', 'Asia/..', 'Asia//Singapore',
                         'Asia/Singapore\n', 'Asia/Singapore;echo'):
                with self.subTest(zone=zone),self.assertRaises(ValueError):
                    build_guest.build(dest,Path('unused'),zone)
                self.assertFalse(dest.exists())
        guest=(BASE/'prepare-lab').read_text()
        self.assertIn('if [ "$source" = sr0 ] && [ -f /local-rtc-zone ]; then',guest)
        self.assertNotIn('hwclock',guest)

    def test_tty_check_only_for_pinned_debian_console(self):
        console=b'''UNSPLIT-ISO-PROBE 1
multi-user.target=active
getty@tty1.service=active
systemd-udevd.service=active
dbus.service=active
UNSPLIT-ISO-PROBE COMPLETE
'''
        iso='debian-13.8.0-amd64-netinst.iso'
        self.assertEqual(snapshot.check_report(console,iso),'console')
        with self.assertRaises(ValueError):
            snapshot.check_report(console,'Fedora-Workstation')
        with self.assertRaises(ValueError):
            snapshot.check_report(console.replace(b'getty@tty1.service=active',b''),iso)
        inactive=console.replace(b'dbus.service=active',b'dbus.service=inactive')
        with self.assertRaises(ValueError):
            snapshot.check_report(inactive,iso)
        minimal=inactive.replace(b'dbus.service=inactive',b'dbus.service=inactive\ndbus-load=not-found')
        self.assertIn('minimal console',snapshot.check_report(minimal,iso))

    def test_catalog(self):
        pins=json.loads((BASE/'catalog.json').read_text())
        self.assertEqual(len(set(pins.values())),9)
        for name,digest in pins.items():
            self.assertRegex(name,r'^[a-zA-Z0-9._-]+\.iso$')
            self.assertRegex(digest,r'^[0-9a-f]{64}$')

    def test_no_persistent_access(self):
        probe=(BASE/'probe').read_text()
        self.assertIn('systemctl --no-block reboot',probe)
        self.assertNotRegex(probe,r'ssh|useradd|authorized_keys|passwd|curl|wget')
        guest=(BASE/'deploy-init').read_text()
        self.assertIn('ssh.service sshd.service ssh.socket sshd.socket',(BASE/'prepare-lab').read_text())
        self.assertNotIn('unsplit-trial',guest)
        self.assertIn('[ -f /prepare-lab ] && [ ! -f /prepare-native ] || exit 1',guest)
        self.assertLess(guest.index('UNSPLIT-NEW'),guest.index('/bin/mke2fs'))
        self.assertLess(guest.index('/bin/e2fsck'),guest.index('UNSPLIT-CLOSED'))

    def test_probe_needs_graphical_target_session_dbus_and_completion(self):
        sample=b'''UNSPLIT-ISO-PROBE 1
graphical.target=active
systemd-udevd.service=active
display-manager.service=active
dbus.service=active
Type=x11
Class=greeter
Active=yes
State=active
UNSPLIT-ISO-PROBE COMPLETE
'''
        self.assertEqual(snapshot.check_report(sample,'mint'),'greeter')
        for old in sample.splitlines():
            with self.subTest(old=old),self.assertRaises(ValueError):
                snapshot.check_report(sample.replace(old,b'inactive'),'mint')
        with self.assertRaises(ValueError):
            snapshot.check_report(sample*2,'mint')
        manager=b'Type=unspecified\nClass=manager-early\nActive=yes\nState=active\n'
        mixed=sample.replace(b'Type=x11',manager+b'Type=wayland')
        self.assertEqual(snapshot.check_report(mixed,'mint'),'greeter')
        for bad in (mixed.replace(b'Type=wayland',b'Type=tty'),
                    mixed.replace(b'Class=greeter\nActive=yes',b'Class=greeter\nActive=no'),
                    mixed.replace(b'State=active\nUNSPLIT',b'State=closing\nUNSPLIT')):
            with self.assertRaises(ValueError):
                snapshot.check_report(bad,'mint')
        plasma=sample.replace(b'Type=x11\nClass=greeter',b'1 978 plasma-setup seat0 1000 user\nType=wayland\nClass=user')
        with self.assertRaises(ValueError):
            snapshot.check_report(plasma,'mint')
        self.assertEqual(snapshot.check_report(plasma,'Fedora-KDE-test.iso'),'initial setup')
