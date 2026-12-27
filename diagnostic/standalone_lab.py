"""Exercise the independent GRUB manager on disposable QEMU disks and OVMF variables."""
import argparse
import contextlib
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

from standalone import build, digest, from_trial, run
from internal import grub_hook

OVMF = Path("/usr/share/OVMF")
MIB = 1024 * 1024
ESP = "ABCD-1234"
MINT = "12345678-1234-1234-1234-0123456789ab"
DIR = "::/EFI/Unsplit"
SERIAL = "serial --speed=115200\nterminal_output serial\n"


def output(*cmd):
    return subprocess.check_output(cmd, text=True).strip()


def sized(file, size):
    with open(file, "xb") as f:
        f.truncate(size * MIB)


def stub(name, script):
    Path(name + ".cfg").write_text(SERIAL + script)
    run("grub-mkstandalone", "-O", "x86_64-efi", "--modules=serial halt reboot chain part_gpt fat search search_fs_uuid echo",
        "--install-modules=normal serial halt reboot chain part_gpt fat search search_fs_uuid echo", "--fonts=", "--locales=",
        "-o", name + ".efi", "boot/grub/grub.cfg=" + name + ".cfg")


def fat(*args, image="esp"):
    run("mcopy", "-o", "-i", image, *args)


def fixture(*, candidate=None, esp=ESP, mint=MINT, part=MINT, temporary_menu=False, graphical=False):
    sized("esp", 96)
    run("mkfs.fat", "-F32", "-i", esp.replace("-", ""), "esp")
    run("mmd", "-i", "esp", "::/EFI", "::/EFI/BOOT", "::/EFI/Microsoft", "::/EFI/Microsoft/Boot")
    stub("start", f"search --fs-uuid --set=root {esp}\nchainloader /EFI/Unsplit/unsplitx64.efi\nboot\n")
    fat("start.efi", "::/EFI/BOOT/BOOTX64.EFI")
    for name in ("windows", "mint", "other"):
        stub(name, f"echo 'PASS {name} handoff'\nhalt\n")
    fat("windows.efi", "::/EFI/Microsoft/Boot/bootmgfw.efi")
    if candidate is None:
        candidate = build(Path("build"), esp, mint, Path("mint.efi"), digest(Path("mint.efi")), part=part,
                          serial=not graphical)
    fat("-s", candidate, "::/EFI/")
    # Other Windows, WinRE and OEM partitions are placeholders.
    sized("disk", 138)
    parts = [f"size=196608, type=U, uuid={part}"] + ["size=2048"] * 3 + ["size=65536"] + ["size=2048"] * 2
    subprocess.run(["sfdisk", "--quiet", "disk"], input="label: gpt\n" + "\n".join(parts) + "\n",
                   text=True, check=True)
    sized("original", 32)
    src = Path("source/boot/grub")
    src.mkdir(parents=True)
    console = SERIAL.replace("terminal_output serial", "terminal_output console serial") if graphical else SERIAL
    (src / "grub.cfg").write_text(console + """set timeout=-1
set default=0
menuentry 'Original Mint' { echo 'PASS original Mint'; halt; }
menuentry 'Advanced options' { echo 'PASS advanced Mint'; halt; }
if [ -f ($root)/boot/grub/custom.cfg ]; then
    source ($root)/boot/grub/custom.cfg
fi
""")
    if temporary_menu:
        (src / "custom.cfg").write_text(grub_hook())
        (src / "unsplit-menu.cfg").write_text("echo 'FAIL recursion'\nhalt\n")
    run("mkfs.ext4", "-q", "-d", "source", "-U", mint, "original")
    with open("disk", "r+b") as disk:
        disk.seek(100 * MIB)
        with open("original", "rb") as srcdisk:
            shutil.copyfileobj(srcdisk, disk)
    sized("other", 32)
    run("mkfs.fat", "other")
    run("mmd", "-i", "other", "::/EFI", "::/EFI/BOOT")
    fat("other.efi", "::/EFI/BOOT/BOOTX64.EFI", image="other")
    sync_esp()


def sync_esp():
    with open("disk", "r+b") as disk, open("esp", "rb") as src:
        disk.seek(MIB)
        shutil.copyfileobj(src, disk)


def state():
    Path("env").write_bytes(subprocess.check_output(
        ["mtype", "-i", "disk@@1048576", DIR + "/settings.env"]))
    return dict(line.split("=", 1) for line in output("grub-editenv", "env", "list").splitlines())


class Guest:
    def __init__(self, usb=False):
        self.usb = usb
        self.mark = 0

    def __enter__(self):
        shutil.copyfile(OVMF / "OVMF_VARS_4M.fd", "vars")
        cmd = ["qemu-system-x86_64", "-machine", "q35,accel=kvm", "-cpu", "host", "-m", "1024",
               "-drive", f"if=pflash,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.fd",
               "-drive", "if=pflash,format=raw,file=vars",
               "-drive", "file=disk,if=none,id=nv,format=raw",
               "-device", "nvme,serial=LAB,drive=nv,bootindex=1", "-display", "none",
               "-serial", "file:serial", "-monitor", "unix:monitor,server,nowait",
               "-no-reboot", "-nic", "none"]
        if self.usb:
            cmd += ["-device", "qemu-xhci", "-drive", "file=other,if=none,format=raw,id=stick",
                    "-device", "usb-storage,drive=stick,bootindex=2"]
        Path("serial").write_bytes(b"")
        self.process = subprocess.Popen(cmd)
        self.control = socket.socket(socket.AF_UNIX)
        for _ in range(100):
            try:
                self.control.connect("monitor")
                return self
            except (ConnectionRefusedError, FileNotFoundError):
                time.sleep(.03)
        self.process.kill()
        self.process.wait()
        raise RuntimeError("monitor missing")

    def __exit__(self, kind, exc, trace):
        self.control.close()
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        if exc:
            print(self.screen()[-1200:])

    def screen(self):
        raw = Path("serial").read_bytes().decode(errors="ignore")
        return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", raw).replace("\r", "")

    def wait(self, text, seconds=12):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            log = self.screen()[self.mark:]
            if text in log:
                self.mark += log.index(text) + len(text)
                time.sleep(.22)
                return
            if self.process.poll() is not None:
                break
            time.sleep(.05)
        raise RuntimeError(f"missing {text!r}")

    def command(self, text):
        self.control.sendall((text + "\n").encode())
        time.sleep(.16)

    def choose(self, n):
        for key in ["up"] * -n + ["down"] * n + ["ret"]:
            self.command("sendkey " + key)

    def passed(self, label):
        self.wait("PASS " + label)
        if self.process.wait(timeout=8) != 0 or "FAIL" in self.screen():
            raise RuntimeError("unexpected handoff")
        print("PASS", label, flush=True)


def main_menu(g, default="Microsoft Windows 11"):
    g.wait("*" + default)
    g.wait("Shut down")
    if "error:" in g.screen() or "grub rescue>" in g.screen():
        raise RuntimeError("GRUB error")


def settings(g, index=4):
    g.choose(index)
    g.wait("Restore Unsplit defaults")


def change(g, index, label, offset=1):
    # Each Esc lands on the first entry in the parent settings page.
    g.choose(index)
    g.wait(label)
    g.choose(offset)
    g.wait("Saved for next startup")
    time.sleep(1.2)
    g.command("sendkey esc")
    g.wait("Restore Unsplit defaults")


def without_original():
    """A saved 'show' preference must never resurrect an unavailable source."""
    fixture()
    # Pin manual selection so handoffs below leave the whole image identical.
    run("grub-editenv", "build/EFI/Unsplit/settings.env", "set", "us_remember=off", "us_wait=wait",
        "us_check=v1-windows-off-none-wait-show-show")
    fat("build/EFI/Unsplit/settings.env", DIR + "/settings.env")
    sync_esp()
    assert state()["us_grub"] == "show"
    sized("empty", 32)
    run("mkfs.ext4", "-q", "-U", MINT, "empty")
    run("tune2fs", "-U", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "original")
    sized("recovery", 32)
    run("mkntfs", "-q", "-F", "-Q", "-L", "Windows RE tools", "recovery")
    for source in ("empty", "original", "recovery", None):
        if source is None:
            run("sfdisk", "--delete", "disk", "5")
        else:
            with open("disk", "r+b") as disk, open(source, "rb") as replacement:
                disk.seek(100 * MIB)
                shutil.copyfileobj(replacement, disk)
        before = digest(Path("disk"))
        with Guest() as g:
            main_menu(g)
            assert "original GRUB" not in g.screen()
            settings(g, 3)
            assert "Original GRUB entry" not in g.screen()
            assert "Other boot devices" in g.screen()
            g.command("sendkey esc")
            main_menu(g)
            g.choose(0 if source in ("empty", "recovery") else 1)
            g.passed("windows handoff" if source in ("empty", "recovery") else "mint handoff")
        assert digest(Path("disk")) == before
        print("PASS no stale Mint entry or setting, partition 5 fixture:", source, flush=True)


def tests():
    # Older installations still have the trial 09 custom.cfg. Preserve the
    # recursion check and also exercise the stock menu after retirement.
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        fixture(temporary_menu=True)
        before = digest(Path("disk"))
        with Guest() as g:
            main_menu(g)
            g.choose(2)
            g.wait("Advanced options")
            g.choose(0)
            g.passed("original Mint")
        assert digest(Path("disk")) == before
    fixture()
    fresh = digest(Path("disk"))
    prefs = state()
    assert (prefs["us_remember"], prefs["us_last"], prefs["us_wait"]) == ("on", "none", "5")
    with Guest() as g:
        main_menu(g)
        g.passed("windows handoff")
    assert state()["us_last"] == "windows"
    with Guest() as g:
        main_menu(g)
        g.choose(1)
        g.passed("mint handoff")
    assert state()["us_last"] == "mint"
    with Guest() as g:
        main_menu(g, "Linux Mint")
        g.passed("mint handoff")
    with Guest() as g:
        main_menu(g, "Linux Mint")
        settings(g, 3)
        change(g, 1, "Remember Windows", -1)
        change(g, 2, "30 seconds", -1)
    prefs = state()
    assert (prefs["us_remember"], prefs["us_last"], prefs["us_wait"]) == ("off", "none", "wait"), prefs
    original_disk = digest(Path("disk"))
    with Guest() as g:
        main_menu(g)
        time.sleep(6)
        g.choose(2)
        g.wait("Advanced options")
        g.choose(1)
        g.passed("advanced Mint")
    with Guest() as g:
        main_menu(g)
        g.choose(0)
        g.passed("windows handoff")
    with Guest(True) as g:
        main_menu(g)
        g.choose(3)
        g.wait("(hd0)")
        g.choose(0)
        g.wait("Boot once from")
        g.choose(0)
        g.passed("other handoff")
    with Guest() as g:
        main_menu(g)
        g.choose(3)
        g.wait("No other UEFI media")
        g.command("sendkey esc")
        main_menu(g)
        g.choose(1)
        g.passed("mint handoff")
    assert digest(Path("disk")) == original_disk
    print("PASS all manual routes leave the disk unchanged", flush=True)
    with Guest() as g:
        main_menu(g)
        settings(g)
        change(g, 0, "Zena (Unsplit)")
        change(g, 1, "Remember Windows")
        change(g, 2, "30 seconds")
        change(g, 3, "Hide original")
        change(g, 4, "Hide other")
        g.command("sendkey esc")
        main_menu(g)
    prefs = state()
    assert [prefs[k] for k in ("us_os", "us_remember", "us_wait", "us_grub", "us_devices")] == [
        "mint", "on", "5", "hide", "hide"], prefs
    print("PASS saved five settings on FAT and returned via Esc", flush=True)
    with Guest() as g:
        main_menu(g, "Linux Mint")
        assert "original GRUB" not in g.screen() and "Boot from another" not in g.screen()
        g.passed("mint handoff")
    assert state()["us_last"] == "mint"
    with Guest() as g:
        main_menu(g, "Linux Mint")
        g.choose(-1)
        g.passed("windows handoff")
    assert state()["us_last"] == "windows"
    with Guest() as g:
        main_menu(g)
        settings(g, 2)
        g.choose(5)
        g.wait("Saved for next startup")
        time.sleep(1.3)
    assert digest(Path("disk")) == fresh, "reset did not restore factory settings"
    print("PASS timeout, hidden choices, remember override, reset and exact disk comparison", flush=True)
    run("grub-editenv", "env", "set", "us_wait=0", "us_os=mint", "default=mint", "timeout=0")
    fat("env", DIR + "/settings.env")
    sync_esp()
    damaged = digest(Path("disk"))
    with Guest() as g:
        g.wait("Invalid settings")
        main_menu(g)
        time.sleep(6)
        g.choose(0)
        g.passed("windows handoff")
    assert digest(Path("disk")) == damaged
    print("PASS invalid state uses manual selection", flush=True)
    fat("build/EFI/Unsplit/settings.env", DIR + "/settings.env")
    fat("windows.efi", DIR + "/mint-09.efi")
    sync_esp()
    altered = digest(Path("disk"))
    with Guest() as g:
        main_menu(g)
        g.choose(1)
        g.wait("Mint loader missing or changed")
        assert "PASS " not in g.screen()
    assert digest(Path("disk")) == altered
    print("PASS substituted Mint loader refused", flush=True)
    run("sfdisk", "--part-uuid", "disk", "1", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    with Guest() as g:
        g.wait("Unsplit disk mismatch")
        assert "Microsoft Windows 11" not in g.screen()
    print("PASS wrong ESP identity refused", flush=True)
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        without_original()


def preview(candidate, esp, mint, part, dest):
    """Capture the actual graphical binary. No user disk or root image is attached."""
    fixture(candidate=candidate, esp=esp, mint=mint, part=part)
    before = digest(Path("disk"))

    def capture(name):
        g.command(f"screendump {name}.png -f png")
        time.sleep(.35)
        shot = Path(name + ".png")
        if not shot.read_bytes().startswith(b"\x89PNG"):
            raise RuntimeError("missing QEMU screenshot")
        shutil.copyfile(shot, dest / shot.name)

    with Guest() as g:
        time.sleep(7)
        capture("menu")
        g.choose(4)
        time.sleep(.6)
        capture("settings")
        g.command("sendkey esc")
        time.sleep(.6)
        g.choose(0)
        g.passed("windows handoff")
    with Guest() as g:
        time.sleep(7)
        g.choose(1)
        # The actual laptop image uses console=tty0. Some emulated graphics
        # adapters go blank here. Check the timed stop independently.
        start = time.monotonic()
        # Sample after the loader checksum and GRUB's PNG decode. The guest
        # runs freely and may already have handed the display to the kernel.
        time.sleep(.38)
        capture("handoff")
        code = g.process.wait(timeout=116)
        elapsed = time.monotonic() - start
        if code or not 87 <= elapsed <= 110:
            raise RuntimeError(f"unexpected guest exit {code} after {elapsed:.1f}s")
        print(f"PASS guest exited after {elapsed:.1f}s on unpaired hardware")
    assert digest(Path("disk")) == before
    print("PASS unchanged synthetic disk. Inspect menu.png, settings.png and handoff.png.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path, help="Private build directory")
    parser.add_argument("--trial", type=Path)
    parser.add_argument("--loader-sha256")
    parser.add_argument("--esp-partuuid")
    args = parser.parse_args()
    if args.preview:
        if not (args.trial and args.loader_sha256 and args.esp_partuuid):
            parser.error("preview needs trial, loader digest and ESP partition identity")
        esp, mint, _ = from_trial(args.trial, args.loader_sha256)
        dest = args.preview.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        if args.preview:
            preview(dest / "EFI/Unsplit", esp, mint, args.esp_partuuid, dest)
        else:
            tests()
