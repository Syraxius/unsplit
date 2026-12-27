"""Host checks for the private, side-by-side UEFI build."""
import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from diagnostic.internal import grub_hook, grub_menu
from diagnostic.standalone import DEFAULTS, DISPLAY, FONT_SIZES, SOURCE, build, font_assets, from_trial, render
from installer.firstboot import member, regular


class StandaloneTests(unittest.TestCase):
    mint = "12345678-1234-1234-1234-0123456789ab"
    esp = "ABCD-1234"
    part = "87654321-4321-4321-4321-ba9876543210"

    def test_general_installer_uses_firmware_display(self):
        from diagnostic.standalone import firmware_display
        from installer.build import DISPLAY_MODULES
        menu = (SOURCE.parents[1] / "installer/iso/native.cfg").read_text()
        display = firmware_display(settle=True, repaint=True)
        self.assertIn("source (memdisk)/boot/grub/display.cfg", menu)
        self.assertIn("set gfxmode=auto", display)
        self.assertLess(display.index("set us_settle=yes"), display.index("terminal_output gfxterm"))
        self.assertIn("set us_repaint=yes", display)
        self.assertEqual(set(DISPLAY_MODULES), {"normal.mod","gfxmenu.mod","efi_gop.mod","gfxterm.mod"})
        self.assertIn('remember_os windows\n            handoff\n            boot', menu)
        self.assertIn('chainloader /EFI/Unsplit/unsplitx64.efi; then handoff; boot;', menu)
        self.assertIn('handoff\n                            if linux "$2/kernel" ro quiet splash noresume', menu)
        self.assertLess(menu.index("sha256sum --check"), menu.rindex("handoff"))
        protected = (SOURCE.parents[1] / "installer/iso/protected.cfg").read_text()
        for config, count in ((menu,1), (protected,2)):
            self.assertEqual(config.count('background_image (memdisk)/boot/grub/clear.png'),count)
            self.assertNotRegex(config, r'(windows|linux|mint)\.png')
        self.assertIn('if [ "$us_graphics" != yes ]', menu)
        self.assertIn("set us_mode=remember", menu)
        self.assertIn("set us_delay=5", menu)
        self.assertEqual(menu.count("00000000-0000-0000-0000-000000000000"), 1)
        if shutil.which("grub-script-check"):
            for program in (menu, display):
                subprocess.run(["grub-script-check"], text=True, input=program, check=True)

    def test_strict_identifiers(self):
        for index in range(3):
            args = [self.esp, self.mint, self.part]
            args[index] += "\nreboot"
            with self.assertRaises(ValueError):
                render(*args)

    def test_menu_scope(self):
        for serial in (False, True):
            start, menu = render(self.esp, self.mint, self.part, serial)
            self.assertIn(self.esp, start)
            self.assertIn(self.part, start)
            self.assertIn("set espdev=duplicate", start)
            self.assertIn("set prefs=$base/settings.env", menu)
            self.assertIn("sha256sum --check", menu)
            self.assertIn("us_wait=5", DEFAULTS)
            self.assertIn("us_remember=on", DEFAULTS)
            self.assertIn("us_check=v1-windows-on-none-5-show-show", DEFAULTS)
            defaults = menu.split("function defaults {")[1].split("}")[0]
            for pair in DEFAULTS[:-1]:
                self.assertIn("set "+pair+"\n", defaults)
            self.assertIn("defaults\n        set us_remember=off\n        set us_wait=wait", menu)
            self.assertEqual(menu.count("save_env "), 1)
            self.assertIn('if [ "$disk" != "$hostdisk" ]', menu)
            self.assertNotIn("--label", menu)
            self.assertIn('submenu "UEFI device  $dev  >"', menu)
            self.assertNotIn("grubenv", menu)
            self.assertNotIn("normal_exit", menu)
            self.assertEqual("terminal_output serial" in start, serial)
            self.assertEqual("terminal_output gfxterm" in menu, not serial)
            if shutil.which("grub-script-check"):
                for source in (start, menu):
                    subprocess.run(["grub-script-check"], text=True, input=source, check=True)

    def test_graphical_start_clears_both_terminals_without_waiting(self):
        _, menu = render(self.esp, self.mint, self.part)
        _, serial = render(self.esp, self.mint, self.part, serial=True)
        self.assertIn(DISPLAY, menu)
        self.assertNotIn(DISPLAY, serial)
        self.assertNotIn("sleep", DISPLAY)
        console, graphics = DISPLAY.split("if terminal_output gfxterm; then")
        self.assertIn("clear\n    set gfxmode=", console)
        self.assertIn("clear\n        set theme=", graphics)
        self.assertLess(menu.index(DISPLAY), menu.index("menuentry "))

    def test_original_grub_requires_the_paired_source(self):
        _, menu = render(self.esp, self.mint, self.part, shutdown_diagnostics=True)
        # The paired migration kit uses the 09d UKI in place of the standalone trial.
        menu = menu.replace("mint-09b.efi", "mint-09d.efi")
        check = menu.split("function original_available {", 1)[1].split("}", 1)[0]
        self.assertIn("-f ($mintdev)/boot/grub/grub.cfg", check)
        self.assertIn("probe --set=mintid --fs-uuid ($mintdev)", check)
        self.assertIn(self.mint, check)
        self.assertIn('if [ "$us_grub" = show -a "$us_original" = yes ]; then', menu)
        self.assertIn('if [ "$us_original" = yes ]; then\n        submenu \'Original GRUB', menu)
        self.assertIn('if original_available; then\n            set unsplit_original=yes', menu)
        self.assertNotIn("Use the original Mint installation", menu)

        def image(text):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as archive:
                def add(name, content):
                    item = tarfile.TarInfo("boot/grub/" + name)
                    item.size = len(content)
                    archive.addfile(item, io.BytesIO(content.encode("ascii")))
                add("menu.cfg", text)
                add("grub.cfg", "stub")
                add("mint.sha256", "digest")
                legacy = (SOURCE / "theme.txt").read_text().replace('desktop-image: "back.png"\n', "")
                for size in FONT_SIZES:
                    add(f"theme-{size}.txt", legacy)
            return buf.getvalue()

        current = image(menu)
        updated = regular(current)
        self.assertEqual(len(updated), len(current))
        self.assertEqual(regular(updated), updated)
        self.assertTrue(member(updated, "back.png")[1].startswith(b"\x89PNG"))
        for size in FONT_SIZES:
            self.assertIn(b'desktop-image: "back.png"', member(updated, f"theme-{size}.txt")[1])
        for invalid in (menu.replace(self.mint, ""), menu + self.mint, menu.replace("original_available", "true")):
            with self.assertRaises(ValueError):
                regular(image(invalid))

    def test_handoff_uses_the_whole_screen(self):
        theme = (SOURCE / "theme.txt").read_text().splitlines()
        for key, value in (("left", "0"), ("top", "0"), ("width", "100%"),
                           ("height", "100%"), ("border", "0")):
            self.assertIn(f'terminal-{key}: "{value}"', theme)
        _, menu = render(self.esp, self.mint, self.part)
        for entry in ("windows", "mint"):
            self.assertRegex(menu, rf"remember {entry}\s+handoff\s+boot\b")
        self.assertNotIn("echo 'Starting ", menu)
        self.assertIn('handoff\n            configfile ($mintdev)/boot/grub/grub.cfg', menu)
        self.assertIn('chainloader "$2/EFI/BOOT/BOOTX64.EFI"; then handoff; boot;', menu)
        self.assertIn("notice 'Mint loader missing or changed.", menu)
        self.assertIn("notice 'Windows loader unavailable.", menu)

    def test_shutdown_trial_preserves_the_old_loader_path(self):
        for serial in (False, True):
            args = self.esp, self.mint, self.part, serial
            start, menu = render(*args)
            new_start, new_menu = render(*args, shutdown_diagnostics=True)
            self.assertEqual(new_start, start)
            self.assertIn("chainloader $base/mint-09b.efi", new_menu)
            delay = "        sleep --interruptible 2\n"
            self.assertEqual(new_menu.count(delay), 0 if serial else 1)
            self.assertEqual(new_menu.replace(delay, "").replace("mint-09b.efi", "mint-09.efi"), menu)

    def test_repaint_is_immediate_and_scoped_to_graphics(self):
        args = self.esp, self.mint, self.part
        opt_in = "        set us_repaint=yes\n"
        for serial in (False, True):
            start, menu = render(*args, serial, shutdown_diagnostics=True, repaint=True)
            old_start, old_menu = render(*args, serial, shutdown_diagnostics=True)
            self.assertEqual(start, old_start)
            self.assertEqual(menu.count(opt_in), int(not serial))
            self.assertNotIn("sleep", menu.split("function defaults", 1)[0])
            self.assertNotIn("export us_repaint", menu)
            self.assertEqual(menu.replace(opt_in, ""),
                             old_menu.replace("        sleep --interruptible 2\n", ""))

    def test_firmware_mode_uses_only_measured_dimensions(self):
        args = self.esp, self.mint, self.part
        _, menu = render(*args, keep_mode=True, shutdown_diagnostics=True, repaint=True)
        display = menu.split("function defaults", 1)[0]
        self.assertIn("set gfxmode=auto\n", display)
        self.assertNotRegex(display, r"\d+x\d+|sleep")
        self.assertLess(display.index("set us_measure"), display.index("terminal_output gfxterm"))
        self.assertLess(display.index("terminal_output gfxterm"), display.index("clear"))
        for size in FONT_SIZES:
            self.assertIn(f"set us_size={size}", display)
        self.assertIn("theme-${us_size}.txt", display)
        self.assertIn("mint-09b.efi", menu)
        if shutil.which("grub-script-check"):
            subprocess.run(["grub-script-check"], text=True, input=menu, check=True)
        self.assertNotIn("us_measure", render(*args, serial=True, keep_mode=True)[1])

    def test_observer_is_opt_in_and_runs_before_first_clear(self):
        args = self.esp, self.mint, self.part
        previous = render(*args, keep_mode=True, repaint=True)[1]
        self.assertNotIn("us_settle", previous)
        for options in (dict(keep_mode=True), dict(repaint=True),
                        dict(serial=True, keep_mode=True, repaint=True)):
            with self.assertRaises(ValueError):
                render(*args, settle=True, **options)
        menu = render(*args, settle=True, keep_mode=True, repaint=True)[1]
        display = menu.split("function defaults", 1)[0]
        self.assertEqual(display.count("set us_settle=yes"), 1)
        self.assertLess(display.index("set us_settle=yes"), display.index("terminal_output gfxterm"))
        self.assertLess(display.index("terminal_output gfxterm"), display.index("clear"))
        self.assertIn("unset us_settle", display)
        self.assertNotIn("sleep", display)
        if shutil.which("grub-script-check"):
            subprocess.run(["grub-script-check"], text=True, input=menu, check=True)

    def test_observer_rejects_older_gop_module_before_build(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "efi_gop.mod").write_bytes(b"stock")
            with self.assertRaisesRegex(ValueError, "missing GOP splash observer"):
                build(root / "out", self.esp, self.mint, root / "loader", "unused",
                      part=self.part, keep_mode=True, settle=True, repaint_modules=root)
            self.assertFalse((root / "out").exists())

    @unittest.skipUnless(shutil.which("grub-mkfont") and
                         Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf").is_file(),
                         "requires GRUB font tools and DejaVu")
    def test_scaled_theme_preserves_geometry_and_stock_assets(self):
        with tempfile.TemporaryDirectory() as work:
            dest = Path(work)
            font_assets(dest, 20, "")
            self.assertEqual((dest / "theme.txt").read_bytes(), (SOURCE / "theme.txt").read_bytes())
            font_assets(dest, 40, "-40")
            theme = (dest / "theme-40.txt").read_text()
            for field in ("Bold 64", "Regular 40", "Regular 34", "item_height = 72",
                          "item_spacing = 10", "item_icon_space = 32", "left = 12%"):
                self.assertIn(field, theme)

    def test_graphical_submenus_have_a_real_desktop_bitmap(self):
        from diagnostic.standalone import assets
        from unittest.mock import patch
        import zlib
        with tempfile.TemporaryDirectory() as work, patch("diagnostic.standalone.font_assets"), \
                patch("diagnostic.standalone.subprocess.run"):
            dest = Path(work)
            assets(dest)
            theme = (SOURCE / "theme.txt").read_text()
            self.assertIn('desktop-image: "back.png"', theme)
            self.assertIn('desktop-color: "#101b2a"', theme)
            clear = (dest / "clear.png").read_bytes()
            self.assertEqual(zlib.decompress(clear.split(b"IDAT", 1)[1]), bytes(8 * (1 + 8 * 3)))
            png = (dest / "back.png").read_bytes()
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(zlib.decompress(png.split(b"IDAT", 1)[1]),
                             (b"\0" + bytes.fromhex("101b2a") * 8) * 8)

    def test_handoff_graphics_only_and_no_extra_wait(self):
        _, menu = render(self.esp, self.mint, self.part)
        _, serial = render(self.esp, self.mint, self.part, serial=True)
        self.assertNotIn("set us_graphics=yes", serial)
        self.assertIn("if terminal_output gfxterm; then\n        set us_graphics=yes", menu)
        function = menu.split("function handoff {", 1)[1].split("}", 1)[0]
        self.assertIn('if [ "$us_graphics" = yes ]; then', function)
        self.assertIn("background_image (memdisk)/boot/grub/clear.png", function)
        self.assertTrue(function.strip().endswith("fi\n    clear"))
        self.assertNotIn("sleep", function)

    def test_require_paired_unmodified_trial(self):
        with tempfile.TemporaryDirectory() as root:
            d = Path(root)
            files = [d / name for name in ("custom.cfg", "unsplit-09.efi", "unsplit-menu.cfg")]
            hook, loader, cfg = files
            hook.write_text(grub_hook())
            loader.write_bytes(b"mock")
            cfg.write_text(grub_menu(self.mint, self.esp))

            def digest(path):
                return hashlib.sha256(path.read_bytes()).hexdigest()

            def manifest():
                (d / "SHA256SUMS").write_text("".join(f"{digest(p)}  {p.name}\n" for p in files))

            manifest()
            expected = digest(loader)
            self.assertEqual(from_trial(d, expected), (self.esp, self.mint, loader))
            with self.assertRaises(ValueError):
                from_trial(d, "a" * 64)
            cfg.write_text(cfg.read_text() + "reboot\n")
            with self.assertRaisesRegex(ValueError, "receipt"):
                from_trial(d, expected)
            manifest()
            with self.assertRaisesRegex(ValueError, "configuration"):
                from_trial(d, expected)
