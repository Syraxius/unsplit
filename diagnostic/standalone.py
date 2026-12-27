"""Build trial 11 in a fresh private directory. Never install or edit boot entries."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

if __package__:
    from .internal import grub_hook, grub_menu
else:
    from internal import grub_hook, grub_menu

SOURCE = Path(__file__).resolve().parent / "grub11"
MODULES = ("part_gpt part_msdos fat ext2 normal probe regexp test loadenv configfile "
           "chain boot efifwsetup halt reboot minicmd sleep hashsum gcry_sha256 "
           "search search_fs_uuid gfxmenu gfxterm gfxterm_background png font efi_gop "
           "all_video gettext keystatus echo true")
DEFAULTS = ("us_os=windows", "us_remember=on", "us_last=none", "us_wait=5",
            "us_grub=show", "us_devices=show", "us_check=v1-windows-on-none-5-show-show")
# Clear the firmware console and then the graphics terminal. Paint the menu
# immediately, without holding the last firmware frame as trials 11b-11e did.
DISPLAY = """if loadfont (memdisk)/boot/grub/fonts/unicode.pf2; then
    clear
    set gfxmode=1280x800,1280x720,1024x768,800x600,auto
    if terminal_output gfxterm; then
        set us_graphics=yes
        loadfont (memdisk)/boot/grub/title.pf2
        loadfont (memdisk)/boot/grub/option.pf2
        loadfont (memdisk)/boot/grub/hint.pf2
        clear
        set theme=(memdisk)/boot/grub/theme.txt
        export theme
    fi
fi"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*cmd):
    subprocess.run(cmd, check=True)


def from_trial(directory, expected):
    """Require the known trial handoff, including exact menu grammar, before reuse."""
    cfg = directory / "unsplit-menu.cfg"
    loader = directory / "unsplit-09.efi"
    files = [directory / "custom.cfg", loader, cfg]
    if any(f.is_symlink() or not f.is_file() for f in files):
        raise ValueError("expected regular trial files")
    if digest(loader) != expected:
        raise ValueError("trial loader differs from the supplied digest")
    checks = "".join(f"{digest(f)}  {f.name}\n" for f in files)
    if (directory / "SHA256SUMS").read_text() != checks:
        raise ValueError("trial files differ from receipt")
    text = cfg.read_text()
    esp = re.findall(r"--set=root (\S+);", text)
    mint = re.findall(r"--set=unsplitdev (\S+);", text)
    if (len(mint) != 1 or len(esp) != 1 or text != grub_menu(mint[0], esp[0])
            or files[0].read_text() != grub_hook()):
        raise ValueError("unexpected trial configuration")
    return esp[0], mint[0], loader


def payload_name(shutdown_diagnostics):
    return "mint-09b.efi" if shutdown_diagnostics else "mint-09.efi"


# PF2 fonts are bitmaps. Choose the nearest size that leaves room for
# the longest labels and the eight menu rows, without changing the mode.
FONT_SIZES = range(12, 65, 4)


def firmware_display(settle=False, *, repaint=False):
    choices = ["        set us_size=20",
               '        if [ -n "$us_width" -a -n "$us_height" ]; then',
               f"            set us_size={FONT_SIZES[0]}"]
    for size in FONT_SIZES[1:]:
        midpoint = size - FONT_SIZES.step // 2
        choices.append(f'            if [ "$us_width" -ge {60 * midpoint} -a "$us_height" -ge {38 * midpoint} ]; then set us_size={size}; fi')
    choices.append("        fi")
    display = """if loadfont (memdisk)/boot/grub/fonts/unicode.pf2; then
    set gfxmode=auto
    set us_measure=yes
    if terminal_output gfxterm; then
        set us_graphics=yes
@SIZES@
        loadfont (memdisk)/boot/grub/title-${us_size}.pf2
        loadfont (memdisk)/boot/grub/option-${us_size}.pf2
        loadfont (memdisk)/boot/grub/hint-${us_size}.pf2
        clear
        set theme=(memdisk)/boot/grub/theme-${us_size}.txt
        export theme
    fi
    unset us_measure
fi""".replace("@SIZES@", "\n".join(choices))
    if settle:
        # The observer runs only on the first GOP setup. Arm it before
        # changing terminals, while the firmware's pixels are still live.
        display = display.replace("    set us_measure=yes",
                                  "    set us_measure=yes\n    set us_settle=yes")
        display = display.replace("    unset us_measure", "    unset us_settle\n    unset us_measure")
    if repaint:
        display = enable_repaint(display)
    return display


def enable_repaint(display):
    return display.replace("set us_graphics=yes", "set us_graphics=yes\n        set us_repaint=yes")


def render(esp, mint, part, serial=False, *, shutdown_diagnostics=False, repaint=False,
           keep_mode=False, settle=False):
    if settle and not (keep_mode and repaint and not serial):
        raise ValueError("settling requires the graphical firmware-mode trial modules")
    grub_menu(mint, esp)  # Same strict identifier grammar as the trial.
    term = "serial --speed=115200\nterminal_output serial" if serial else ""
    if not re.fullmatch(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", part):
        raise ValueError("invalid ESP partition identity")
    start = ((SOURCE / "start.cfg").read_text().replace("@PART@", part).replace("@ESP@", esp)
             .replace("@TERMINAL@", term))
    display = firmware_display(settle) if keep_mode else DISPLAY
    if repaint:
        display = enable_repaint(display)
    elif shutdown_diagnostics:
        # Retain the 11e splash workaround during the shutdown investigation.
        display = display.replace("        clear\n", "        sleep --interruptible 2\n        clear\n")
    return start, ((SOURCE / "menu.cfg").read_text().replace("@ESP@", esp).replace("@MINT@", mint)
                   .replace("@MINT_EFI@", payload_name(shutdown_diagnostics))
                   .replace("@TERMINAL@", term).replace("@DISPLAY@", "" if serial else display))


def font_assets(tmp, size, suffix):
    fonts = Path("/usr/share/fonts/truetype/dejavu")
    theme = (SOURCE / "theme.txt").read_text()
    for name, points, face, family in (("title", 32, "DejaVuSans-Bold.ttf", "Bold"),
                                        ("option", 20, "DejaVuSans.ttf", "Regular"),
                                        ("hint", 17, "DejaVuSans.ttf", "Regular")):
        scaled = round(points * size / 20)
        run("grub-mkfont", "-r", "32-126", "-s", str(scaled), "-o",
            tmp / f"{name}{suffix}.pf2", fonts / face)
        theme = theme.replace(f'{family} {points}"', f'{family} {scaled}"')
    theme = re.sub(r"(item_height|item_spacing|item_icon_space) = (\d+)",
                   lambda m: f"{m[1]} = {round(int(m[2]) * size / 20)}", theme)
    (tmp / f"theme{suffix}.txt").write_text(theme)


def assets(tmp, keep_mode=False):
    if keep_mode:
        for size in FONT_SIZES:
            font_assets(tmp, size, f"-{size}")
    else:
        font_assets(tmp, 20, "")
    # Clear the entire firmware framebuffer before the OS draws its own splash.
    (tmp / "clear.png").write_bytes(solid_tile("000000"))
    # Some GRUB builds try to scale an absent desktop image when entering
    # a submenu. Supply an opaque image matching the fallback desktop color.
    (tmp / "back.png").write_bytes(solid_tile("101b2a"))
    (tmp / "focus_c.png").write_bytes(solid_tile("64dfc9"))


def solid_tile(color):
    import struct
    import zlib
    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload)))
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + bytes.fromhex(color) * 8) * 8))
        + chunk(b"IEND", b""))


def build(out, esp, mint, loader, expected, *, part, serial=False, shutdown_diagnostics=False,
          repaint_modules=None, keep_mode=False, settle=False):
    start, menu = render(esp, mint, part, serial, shutdown_diagnostics=shutdown_diagnostics,
                         repaint=repaint_modules is not None, keep_mode=keep_mode, settle=settle)
    if settle and b"us_splash_result" not in (Path(repaint_modules) / "efi_gop.mod").read_bytes():
        raise ValueError("missing GOP splash observer")
    name = payload_name(shutdown_diagnostics)
    if digest(loader) != expected:
        raise ValueError("wrong EFI payload")
    run("grub-file", "--is-x86_64-efi", loader)
    out.mkdir(mode=0o700)
    target = out / "EFI" / "Unsplit"
    target.mkdir(parents=True)
    image = target / name
    shutil.copyfile(loader, image)
    if digest(image) != expected:
        raise ValueError("payload copy mismatch")
    env = target / "settings.env"
    run("grub-editenv", env, "create")
    run("grub-editenv", env, "set", *DEFAULTS)
    binary = target / "unsplitx64.efi"
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        (tmp / "grub.cfg").write_text(start)
        (tmp / "menu.cfg").write_text(menu)
        run("grub-script-check", tmp / "menu.cfg")
        (tmp / "mint.sha256").write_text(f"{expected}  /EFI/Unsplit/{name}\n")
        run("grub-script-check", tmp / "grub.cfg")
        modules = MODULES
        if serial:
            modules += " serial"
        else:
            if keep_mode:
                # Let EFI GOP own display setup. Native PCI drivers can pick
                # a different mode even when the firmware has a usable one.
                modules = modules.replace("all_video ", "")
            assets(tmp, keep_mode)
        source = [] if repaint_modules is None else ["-d", repaint_modules]
        run("grub-mkstandalone", *source, "-O", "x86_64-efi", "--locales=", "--themes=",
            "--fonts=unicode", "--modules=" + modules, "-o", binary,
            *(f"boot/grub/{p.name}={p}" for p in sorted(tmp.iterdir())))
    run("grub-file", "--is-x86_64-efi", binary)
    files = sorted(target.iterdir())
    (out / "SHA256SUMS").write_text("".join(f"{digest(p)}  {p.relative_to(out)}\n" for p in files))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--loader-sha256", required=True)
    parser.add_argument("--esp-partuuid", required=True)
    args = parser.parse_args()
    build(args.output, *from_trial(args.trial, args.loader_sha256), args.loader_sha256, part=args.esp_partuuid)
