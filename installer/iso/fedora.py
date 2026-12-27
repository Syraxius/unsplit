"""Package a filesystem checker for the Fedora ISO qualification image."""
import subprocess


def install(root, once, *, native=False):
    script = root/'shutdown'
    text = script.read_text()
    start = text.index('phase="verify active session marker"')
    end = text.index('# The last users',start)
    verify = once(text[start:end], 'session=1\n', '')
    verify = once(verify, '[ "$(stat -c %h "$image")" = 1 ]',
                  '[ "$(stat -c %h "$image")" = 1 ] || exit 1')
    tail = text.index('phase="check Linux loop mapping"',end)
    finish = text.index('phase="unmount Windows storage"',tail)
    checker = root/'bin/fsck.unsplit'
    if checker.exists() or checker.is_symlink():
        raise ValueError('Unexpected filesystem checker')
    checker.write_text('''#!/bin/busybox sh
# This checker runs only in the private shutdown RAM disk after the pivot.
set -eu
set -o pipefail
export PATH=/bin LC_ALL=C HOME=/
umask 077
[ "$PPID" = 1 ] && [ "$#" = 1 ] || exit 1
[ "$(cat /sys/fs/selinux/enforce)" = 1 ] || exit 1
. /profile
host=/dev/nvme0n1p3
grep -q "^$host /outer ntfs3 rw," /proc/mounts
loop=$(cat /device)
echo "$loop" | grep -Eq '^/dev/loop[0-9]+$'
phase=verify
trap 'echo "Filesystem checker stopped at $phase"' EXIT
''' + verify + '''
[ -f "$marker" ] && [ ! -L "$marker" ] && [ "$(stat -c %h "$marker")" = 1 ] || exit 1
if [ "$1" = verify ]; then trap - EXIT; exit 0; fi
[ "$1" = close ] && [ -n "$new_uuid" ] || exit 1
if grep -qE "^$loop | /oldroot " /proc/mounts; then exit 1; fi
''' + text[tail:finish] + 'trap - EXIT\n')
    checker.chmod(0o700)
    script.write_text(text[:start]+'''phase="verify active session marker"
/bin/fsck.unsplit verify
''' + text[end:tail] + '''phase="check and close Linux filesystem"
/bin/fsck.unsplit close
''' + text[finish:])
    if native:
        checker.write_text(once(checker.read_text(), 'host=/dev/nvme0n1p3','host=$(cat /host-device)'))
        probe=root/'label-checker'
        probe.write_text('#!/bin/sh\nset -eu\ntrap finish EXIT\n')
    else:
        probe = root/'iso-probe'
    probe.write_text(once(probe.read_text(),'trap finish EXIT', '''trap finish EXIT
if [ -f /run/initramfs/bin/fsck.unsplit ]; then
    # Apply the distro's normal label for fsck tools to this one checker.
    checker=/run/initramfs/bin/fsck.unsplit
    [ "$(getenforce)" = Enforcing ] || exit 1
    label=$(matchpathcon -n /usr/sbin/fsck.unsplit) || exit 1
    [ "$label" = system_u:object_r:fsadm_exec_t:s0 ] || exit 1
    chcon "$label" "$checker" || exit 1
    [ "$(stat -c %C "$checker")" = "$label" ] || exit 1
fi'''))
    if native:
        probe.write_text(once(probe.read_text(), 'trap finish EXIT', ''))
        (root/'unsplit-label.service').write_text("""[Unit]
Description=Label the Unsplit filesystem checker
DefaultDependencies=no
After=systemd-remount-fs.service
Before=sysinit.target
[Service]
Type=oneshot
ExecStart=/bin/sh /run/label-checker
""")
    else:
        probe.write_text(once(probe.read_text(), 'echo "waited=$i"', '''echo "waited=$i"
if [ -f /run/initramfs/bin/fsck.unsplit ]; then
    echo "Unsplit checker ready, SELinux enforcing"
fi'''))
    for path in [checker, script, probe]:
        subprocess.run(['sh','-n',path],check=True)
