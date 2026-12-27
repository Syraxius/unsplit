"""Local, disposable OVMF guest only. Never give this lab a personal recovery key."""
import json
from pathlib import Path
import re
import socket
import subprocess
import time
import uuid


def password(path):
    value = path.read_bytes()
    if not re.fullmatch(rb'[0-9]{6}(?:-[0-9]{6}){7}', value):
        raise ValueError('Expected a synthetic password for the disposable disk')
    return value


def bind(root, part, *, desktop_esp=None):
    """Rebind a verified overlay *before* signing it under the disposable test key."""
    esp, build = str(uuid.UUID(desktop_esp)) if desktop_esp else str(uuid.uuid4()), uuid.uuid4().hex
    for field,value in (('bound-part',part),('bound-esp',esp),('mint-build',build),
                        ('bound-root',build),('key-volume','lab-numerical')):
        (root/field).write_text(value+'\n')
    script = root/'mint-bitlocker'
    check = "grep -Eq '^[0-9a-f]{4}-[0-9a-f]{4}$' /key-volume"
    data = script.read_text()
    if data.count(check) != 1:
        raise ValueError('Unexpected Mint key volume check')
    script.write_text(data.replace(check,'grep -Fxq lab-numerical /key-volume'))
    script = root/'protected-host'
    before,rest = script.read_text().split('    find_key() {')
    _,after = rest.split('    mkdir /run/secret\n')
    # Batch mode can fail silently. Record the result without logging input.
    command = '/bin/cryptsetup open --readonly --batch-mode --type bitlk --key-file "$2" "$physical" unsplit-host'
    if after.count(command) != 1:
        raise ValueError('Unexpected Mint read-only unlock command')
    after = after.replace(command,command+''' || {
            result=$?
            echo "LAB read-only unlock failed ($result)"
            exit "$result"
        }''')
    size = 21 << 30 if desktop_esp else 510 << 20
    script.write_text(before+'''    [ "$key_volume" = lab-numerical ] && [ -f /protected-tpm ] || exit 1
    [ "$(cat /sys/class/dmi/id/product_name)" = UnsplitFixture ] &&
        [ "$(/bin/blockdev --getsize64 "$physical")" = '''+str(size)+''' ] &&
        [ "$(tr -d ' ' </sys/class/nvme/nvme0/serial)" = UOS-LAB ] || exit 1
    read_external() {
        /bin/fixture-prompt || stop "Fixture pairing canceled."
    }
    mkdir /run/secret
'''+after)
    for name in ('protected-host','mint-bitlocker'):
        subprocess.run(['sh','-n',root/name],check=True)
    subprocess.run(['cc','-static','-std=c11','-O2','-Wall','-Wextra','-Werror',
                    Path(__file__).with_name('fixture-prompt.c'),'-o',root/'bin/fixture-prompt'],check=True)
    return esp,build


def keyboard(case,path,*,system=False):
    """Send test input to tty1 only when the guest confirms that echo is off."""
    if case not in ('cancel','wrong-password','bad-request','enroll','lost-seal'):
        return None

    def type_test(log,guest):
        def wait_for(marker):
            deadline = time.monotonic()+40
            while marker not in log.read_bytes():
                if guest.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError('Missing lab keyboard prompt during '+case)
                time.sleep(.1)

        wait_for(b'Unsplit awaiting local consent' if system else b'LAB awaiting pairing choice')
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(log.parent/'keys'))
            with sock.makefile('rb') as reader:
                def send(command, **options):
                    sock.sendall(json.dumps({'execute':command,'arguments':options}).encode()+b'\n')
                    while True:
                        result = json.loads(reader.readline())
                        if 'return' in result:
                            break
                        if 'event' not in result:
                            raise RuntimeError('Virtual keyboard input failed')
                def press(key):
                    send('send-key',keys=[{'type':'qcode','data':key}],**{'hold-time':20})
                    time.sleep(.06)
                if 'QMP' not in json.loads(reader.readline()):
                    raise RuntimeError('Unexpected virtual keyboard endpoint')
                send('qmp_capabilities')
                if case == 'cancel':
                    press('esc')
                    return
                press('p')
                wait_for(b'Unsplit masked input ready' if system else b'LAB masked entry ready')
                digits = password(path).replace(b'-',b'')
                if case == 'wrong-password':
                    digits = b'0'*48 if digits != b'0'*48 else b'000011'*8
                for digit in digits:
                    press(chr(digit))
                press('ret')
    return type_test


def check_output(work,case,path,prompted):
    value = password(path)
    markers = [value,value.replace(b'-',b'')]
    log = (work/(case+'.log')).read_bytes()
    if log.count(b'LAB awaiting pairing choice') != int(prompted):
        raise RuntimeError('Unexpected pairing prompt count during '+case)
    if any(secret in log for secret in markers):
        raise RuntimeError('Test password in guest log')
    if case in ('enroll','resume'):
        with (work/'disk.raw').open('rb') as disk:
            tail = b''
            while chunk := disk.read(1<<20):
                buf = tail+chunk
                if any(secret in buf for secret in markers):
                    raise RuntimeError('Test password on disk')
                tail = buf[-len(value):]
