"""Build the contents of a protected boot image from a trusted native conversion.

For qualification, never sign content from an arbitrary downloaded ISO. Signing
and enrollment are separate operations. The builder uses a disposable policy
signing key. No BitLocker key enters the builder.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

from build_guest import native_template, restart_tools, binary
from secure_boot_lab import command_line

HERE = Path(__file__).resolve().parent


def binding(part, image, external=None):
    part, image = uuid.UUID(part), uuid.UUID(image)
    if not part.int or not image.int or part == image:
        raise ValueError('Choose a Windows partition and a distinct Linux installation.')
    if external is not None and not re.fullmatch('[a-fA-F0-9]{4}-[a-fA-F0-9]{4}', external):
        raise ValueError('Expected the FAT volume ID of the registered startup key.')
    return {'bound-part': str(part), 'bound-root': image.hex,
            'key-volume': external.lower() if external else 'none'}


def overlay(root, fields):
    # Refresh the trusted startup and shutdown scripts together. Reuse the
    # converted kernel's module tree, profile and root identity.
    native_template(root)
    shutil.copyfile(HERE/'protected-host', root/'protected-host')
    for name, value in fields.items():
        (root/name).write_text(value + '\n', encoding='ascii')
    restart_tools(root)
    if fields['key-volume'] != 'none':
        binary(root, 'cryptsetup', shutil.which('cryptsetup'))


def measured_tools(root):
    shutil.copyfile(HERE/'pcr-phase', root/'pcr-phase')
    binary(root, 'systemd-creds', shutil.which('systemd-creds'))
    binary(root, 'tpm2', shutil.which('tpm2'))
    # The device TCTI is dynamically loaded by tpm2-tools and systemd.
    libs = subprocess.check_output(['ldd', shutil.which('tpm2')], text=True)
    base = Path(re.search(r'libtss2-esys\.so\.0 => (/\S+)', libs)[1]).parent
    for name in ('libtss2-tcti-device.so.0', 'libtss2-rc.so.0'):
        shutil.copy2(base/name, root/'lib/x86_64-linux-gnu'/name)


def driver_policy(root, command):
    # Let the distribution kernel import enrolled driver keys. Require
    # signature enforcement and a read-only variable store before unlock.
    args=command.split()
    if args.count('efi=noruntime')!=1 or 'console=tty0' not in args:
        raise ValueError('Review the signed graphical kernel command line')
    args.remove('efi=noruntime')
    args.extend(('module.sig_enforce=1','systemd.mask=fwupd.service'))
    path=root/'protected-host'
    mark='physical=$win\n'
    text=path.read_text()
    if text.count(mark)!=1:
        raise ValueError('Unexpected driver policy location')
    text=text.replace(mark,'''[ "$(cat /sys/module/module/parameters/sig_enforce)" = Y ] || stop "Signed kernel modules are required."
/bin/mount -n -t efivarfs -o ro,nosuid,nodev,noexec efivarfs /sys/firmware/efi/efivars
grep -q '^efivarfs /sys/firmware/efi/efivars efivarfs ro,' /proc/mounts
'''+mark)
    path.write_text(text)
    subprocess.run(['sh','-n',path],check=True)
    (root/'pcr-runtime').touch()
    return ' '.join(args)


def shutdown_proof(root, esp):
    """Enable paired, automatic closure only for the app's signed UKIs."""
    (root/'proof-esp').write_text(str(uuid.UUID(esp))+'\n',encoding='ascii')
    shutil.copyfile(HERE/'switch-proof', root/'switch-proof')
    binary(root, 'fsck.fat', shutil.which('fsck.fat'))
    for name, before, after in (
        ('init', '    open_host ro\n', '''    if [ "$key_volume" = none ]; then
        while read -r mod; do insmod "$mod"; done </load-crypto
    fi
    /bin/busybox sh /switch-proof check "$physical" "$token"
    open_host ro
'''),
        ('init', 'cp -a /bin /lib /lib64 /shutdown /profile "$dir/"',
         'cp -a /bin /lib /lib64 /shutdown /profile /bound-part /proof-esp /switch-proof "$dir/"'),
        ('shutdown', '    echo "UNSPLIT-CLOSED $(/bin/sha256sum /switch | cut -d\' \' -f1)"',
         '''    phase="verify final shutdown on EFI"
    /bin/busybox sh /switch-proof commit "$host" "$token"''')):
        path = root / name
        text = path.read_text()
        if text.count(before) != 1:
            raise ValueError('Review the signed startup and shutdown templates')
        path.write_text(text.replace(before, after))
        subprocess.run(['sh','-n',path],check=True)


def recurring_menu(root, esp, build, image):
    """Specialize the reviewed dual-receipt menu for a newly converted root."""
    import hashlib
    from mint_menu import LAST
    if not re.fullmatch(r'(?!0{32})[0-9a-f]{32}',build):
        raise ValueError('Invalid menu binding')
    diag = HERE.parents[1]/'diagnostic'
    seed = hashlib.sha256(('Unsplit-Initial-1 '+image+' '+build+'\n').encode()).hexdigest()
    for name, value in [('mint-build',build),('mint-seed',seed),('bound-esp',str(uuid.UUID(esp)))]:
        (root/name).write_text(value+'\n','ascii')
    (root/'last-linux').write_bytes(LAST)
    binary(root,'fsck.fat',shutil.which('fsck.fat'))
    with tempfile.TemporaryDirectory() as tmp:
        tool = Path(tmp)/'servicing'
        subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror',diag/'mint-servicing.c',
                        '-lhivex','-o',tool],check=True)
        binary(root,'mint-servicing',tool)

    def change(text, before, after):
        if text.count(before)!=1:
            raise ValueError('Review the recurring startup and shutdown hooks')
        return text.replace(before, after)

    # Reuse the same nonce/parent checks and two-file EFI commit. Here the
    # physical devices are resolved from the signed GUIDs on every boot.
    proof = (diag/'mint-menu-proof').read_text()
    proof = change(proof,'esp=/dev/nvme0n1p1','''physical=$(cat /host-device)
[ "$(/bin/blkid -p -s PART_ENTRY_UUID -o value "$physical" | tr A-Z a-z)" = "$(cat /bound-part)" ]
parent=$(dirname "$(readlink -f "/sys/class/block/$(basename "$physical")")")
esp=
for p in "$parent"/*/partition; do
    [ -f "$p" ] || continue
    dev=/dev/$(basename "$(dirname "$p")")
    id=$(/bin/blkid -p -s PART_ENTRY_UUID -o value "$dev" | tr A-Z a-z || :)
    [ "$id" = "$(cat /bound-esp)" ] || continue
    [ -z "$esp" ]
    [ "$(/bin/blkid -p -s PART_ENTRY_TYPE -o value "$dev" | tr A-Z a-z)" = c12a7328-f81f-11d2-ba4b-00a0c93ec93b ]
    esp=$dev
done
[ -n "$esp" ]''')
    proof = change(proof,'--getro /dev/nvme0n1p3','--getro "$physical"')
    (root/'menu-proof').write_text(proof)
    auto = (diag/'mint-auto').read_text().replace('GCONV_PATH=/gconv','GCONV_PATH=/lib/gconv')
    auto = change(auto,'cp /mint-build /bound-esp','cp /mint-build /bound-part /bound-esp')
    init = (root/'init').read_text()
    init = change(init,'    open_host ro\n','''    [ "$key_volume" = none ]
    while read -r mod; do insmod "$mod"; done </load-crypto
    echo "$physical" >/host-device
    open_host ro
''')
    init = change(init,'if [ -f /protected-host ] || [ -f /restart-only ]; then restart=yes; fi',
                  '[ ! -e /restart-only ]\n'+auto)
    start = init.index('    if [ -e "$dest/closed" ]')
    end = init.index('    [ -f "$img" ]',start)
    init = init[:start]+'    check_mint_request\n'+init[end:]
    init = change(init,'if [ -f "$dest/closed" ]; then rm "$dest/closed"; fi','consume_mint_request')
    (root/'init').write_text(init)
    shutdown = (root/'shutdown').read_text()
    shutdown = change(shutdown,'phase="record checked ext4"',
                      'phase="record checked ext4"\n    [ -f /mint-request ] && [ -f /expected ] || exit 1')
    start = shutdown.index('if [ -f /secure-mint ]; then\n    [ "$(/bin/blockdev')
    end = shutdown.index('trap - EXIT',start)
    shutdown = shutdown[:start]+'''phase="save final shutdown receipt"
[ -f /mint-request ]
(printf 'mint-checked '; cat /mint-request) | /bin/sha256sum | cut -d' ' -f1 >/next
/menu-proof commit /expected
echo "Unsplit    Shutdown verified."
'''+shutdown[end:]
    (root/'shutdown').write_text(shutdown)
    for name in ('init','shutdown','menu-proof'):
        (root/name).chmod(0o755)
        subprocess.run(['sh','-n',root/name],check=True)


def unsigned_image(source, output, part, external=None, *, serial=False, policy=None, esp=None,
                   proof_esp=None, recurring=None, recovery_protector_id=None):
    fields = (source/'manifest').read_text('ascii').splitlines()
    ids = binding(part, fields[1], external)
    if recovery_protector_id is not None:
        from mint_bitlocker import recovery_volume, prompt_binary
        if external is not None or policy is None or serial or not proof_esp or recurring is not None:
            raise ValueError('Local recovery requires an exclusive, measured, one-time pairing')
        ids['key-volume'] = recovery_volume(recovery_protector_id)
    encrypted = ids['key-volume'] != 'none'
    if (policy is None) != (esp is None) or (policy is not None and
            (not encrypted or uuid.UUID(esp) in (uuid.UUID(part), uuid.UUID(fields[1]), uuid.UUID(int=0)))):
        raise ValueError('Measured boot requires a separate ESP, a policy and an enrollment medium')
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    cmd = command_line(ids['bound-part'], serial=serial)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        root = tmp/'root'
        overlay(root, ids)
        if recovery_protector_id is not None:
            # Keep the paired Mint and USB profiles unchanged. Bind this
            # local-only prompt to the reviewed key ID inside the signed UKI.
            reader=root/'bin/recovery-prompt'
            with reader.open('xb') as output_file:
                output_file.write(prompt_binary())
            reader.chmod(0o755)
            path=root/'protected-host'
            text=path.read_text()
            guard='[ -f /mint-bitlocker ]'
            if text.count(guard)!=1:
                raise ValueError('Review the signed recovery prompt guard')
            path.write_text(text.replace(guard,'[ "$key_volume" = "'+ids['key-volume']+'" ]'))
            subprocess.run(['sh','-n',path],check=True)
        if recurring is not None and (proof_esp is None or external is not None):
            raise ValueError('Persistent menus require a paired unencrypted host')
        if proof_esp is not None:
            cmd=driver_policy(root,cmd)
            if (uuid.UUID(proof_esp) in (uuid.UUID(part),uuid.UUID(fields[1]),uuid.UUID(int=0)) or
                    (encrypted and (policy is None or uuid.UUID(esp)!=uuid.UUID(proof_esp)))):
                raise ValueError('Invalid shutdown proof pairing')
            if recurring is None:
                shutdown_proof(root,proof_esp)
            else:
                recurring_menu(root, proof_esp, recurring, fields[1])
        extra = []
        if policy is not None:
            measured_tools(root)
            (root/'bound-esp').write_text(str(uuid.UUID(esp))+'\n', encoding='ascii')
            shutil.copyfile(HERE/'protected-tpm', root/'protected-tpm')
            extra = ['--pcr-private-key', policy.with_suffix('.key'),
                     '--pcr-public-key', policy.with_suffix('.pem'),
                     '--pcr-banks=sha256', '--phases=enter-initrd']
        ramdisk = tmp/'initrd'
        with (source/'ramdisk').open('rb') as base, ramdisk.open('xb') as result:
            shutil.copyfileobj(base, result)
            subprocess.run(['bash', '-eo', 'pipefail', '-c',
                            'find . -print0 | sort -z | cpio --quiet --null --owner=0:0 -o -H newc | gzip -1'],
                           cwd=root, stdout=result, check=True)
        subprocess.run(['ukify', 'build', '--config=/dev/null', '--no-sign-kernel',
                        '--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub',
                        '--linux', source/'kernel', '--initrd', ramdisk,
                        '--cmdline', cmd, '--uname', fields[2], '--os-release=ID=unsplit\nPRETTY_NAME="Unsplit Linux"',
                        *extra, '--output', output], check=True)
