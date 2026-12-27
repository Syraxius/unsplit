"""Bundle Windows setup, source tree and SHA-256 list in a new directory."""
import argparse
import base64
import hashlib
import json
import importlib.util
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import uuid
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release

VERSION = release.VERSION
PREFIX = "unsplit-" + VERSION
SETUP = "Unsplit-Setup.exe"
RESTART_APP = "Unsplit-Restart-Trial.exe"
# Reserve 1..99 of the third MSI field for preview revisions of this minor.
major, minor, revision = re.fullmatch(r"(\d+)\.(\d+)\.0-alpha\.(\d+)", VERSION).groups()
if not 0 < int(revision) < 100:
    raise ValueError("assign a new MSI version range")
MSI_VERSION = ".".join((major, minor, revision))
PRODUCT = str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/syraxius/unsplit/" + MSI_VERSION)).upper()
NATIVE_PRODUCT = str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/syraxius/unsplit/iso/" + MSI_VERSION)).upper()


def native_package(path):
    """Give the native installer independent MSI identities and paths."""
    xml = path.read_text()
    if xml.count('UpgradeCode="') != 1 or xml.count(' Guid="') != 3:
        raise ValueError("Review the native MSI component identities")
    def identity(match):
        # Preserve upgrade detection, but give moved component paths new IDs.
        label = "unsplit-iso" if match.group().startswith("DB4BB0DA-") else "unsplit-app-21"
        return str(uuid.uuid5(uuid.UUID(match.group()), label)).upper()
    xml = re.sub(r'[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}', identity, xml)
    path.write_text(xml.replace('Unsplit (Windows Preview)', 'Unsplit')
                    .replace('Unsplit Planner', 'Unsplit').replace('Name="Unsplit Preview"', 'Name="Unsplit"')
                    .replace('<Directory Id="ProgramMenuFolder">','<Directory Id="ProgramMenuFolder"><Directory Id="UnsplitMenu" Name="Unsplit">')
                    .replace('<Shortcut Id="Shortcut"', '<RemoveFolder Id="RemoveUnsplitMenu" On="uninstall"/>\n          <Shortcut Id="Shortcut"')
                    .replace('</Component>\n      </Directory>\n    </Directory>', '</Component>\n      </Directory></Directory>\n    </Directory>')
                    .replace('Linux Mint media and disk planning on Windows', 'Install Linux alongside Windows and boot natively')
                    .replace(r'Software\Unsplit\Planner', r'Software\Unsplit\ISO'))

WINDOWS_FILES = {"LICENSE.txt": "LICENSE"}


def run(*cmd, **kwargs):
    subprocess.run(cmd, check=True, **kwargs)


def icons(svg, dest):
    frames = []
    for size in (16, 32, 48, 128, 256):
        png = subprocess.check_output(["rsvg-convert", "-w", str(size), "-h", str(size), svg])
        frames.append((size, png))
    directory = struct.pack("<HHH", 0, 1, len(frames))
    data = bytearray()
    for size, png in frames:
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png),
                                 6 + 16 * len(frames) + len(data))
        data.extend(png)
    dest.write_bytes(directory + data)


def windows_launcher(src):
    source=(src/"installer/iso/vm.py").read_text()
    shared, _=source.split("# Standalone qualification CLI.")
    return shared+"if __name__ == '__main__':\n    windows_main(sys.argv[1:])\n"


def copy_launcher(launcher, guest):
    """Embed only verified conversion files produced locally by build_guest.py."""
    if guest.is_symlink() or (guest/'SHA256SUMS').is_symlink():
        raise ValueError("Select the original guest directory")
    encoded = {}
    sums = ""
    for name in ("initrd", "vmlinuz"):
        path = guest/name
        if (path.is_symlink() or not path.is_file()
                or not 1024**2 <= path.stat().st_size <= 64*1024**2):
            raise ValueError("Invalid copy guest")
        data = path.read_bytes()
        sums += hashlib.sha256(data).hexdigest() + "  " + name + "\n"
        encoded[name] = base64.b64encode(data)
    if sums != (guest/'SHA256SUMS').read_text() or launcher.count("COPY_GUEST = None") != 1:
        raise ValueError("Unexpected guest checksum or launcher format")
    return launcher.replace("COPY_GUEST = None", "COPY_GUEST = " + repr(encoded))


# Debian GRUB 2.12-9+deb13u4. See iso/build-display.sh for the complete rebuild.
DISPLAY_MODULES = {
    "normal.mod": "536c88b70dd567e22c4484a01a8ea7ca02812687d7a16cf6d72fecd8d407fdc0",
    "gfxmenu.mod": "df83010d590aae82944dc124f24788f4f15433c9d2186e83687680c746e781e7",
    "gfxterm.mod": "17300ffca0512ee01cd18b2eb3436bf87b20ba78cf966cc1ed4cc55ca483a993",
    "efi_gop.mod": "2a53d251c17514cce225640dae1fe42fb5bf008adab5cac444b6557b2c9c35b5",
}


def native_menu(config, output, *, sbat=None, checksums=None, signed_settings=False):
    from diagnostic import standalone
    run("grub-script-check", config)
    modules = ("part_gpt fat normal configfile regexp probe test echo chain linux boot loadenv "
               "hashsum gcry_sha256 sleep reboot halt efifwsetup minicmd gettext keystatus true "
               "gfxmenu gfxterm gfxterm_background png font efi_gop")
    if sbat is not None:
        if checksums is None:
            raise ValueError("Missing approved EFI image digest")
        # A sealed profile launches only a pre-approved EFI image. There
        # is no separate kernel or editable command line.
        modules = " ".join(m for m in modules.split() if m not in ("linux","loadenv","minicmd"))
        if signed_settings:
            # Only the signed persistent menu accepts named scalar preferences.
            modules += " loadenv"
    patched = Path(os.environ.get("UNSPLIT_GRUB_DISPLAY", ROOT / "dist/grub-display"))
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        stock = Path("/usr/lib/grub/x86_64-efi")
        source = shutil.copytree(stock, root / "modules")
        for name, expected in DISPLAY_MODULES.items():
            path = patched / name
            data = path.read_bytes() if path.is_file() and not path.is_symlink() else b""
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"Missing or incorrect {path}. Rebuild with installer/iso/build-display.sh")
            (source / name).write_bytes(data)
        assets = root / "assets"
        assets.mkdir()
        if sbat is not None:
            (assets / "approved").write_text(checksums, encoding="ascii")
        standalone.assets(assets, keep_mode=True)
        display = assets / "display.cfg"
        display.write_text(standalone.firmware_display(settle=True, repaint=True) + "\n")
        run("grub-script-check", display)
        # The unsigned profile pairs on Windows. The signed profile always
        # finishes pairing before signing, including its SBAT metadata.
        run("grub-mkstandalone", "-d", source, "-O", "x86_64-efi", "--locales=", "--fonts=unicode",
            *([] if sbat is None else ["--sbat="+str(sbat)]),
            "--themes=", "--compress=no", "--core-compress=none", "--install-modules=" + modules,
            "--modules=" + modules, "-o", output, "boot/grub/grub.cfg=" + str(config.resolve()),
            *(f"boot/grub/{p.name}={p}" for p in sorted(assets.iterdir())))
    run('grub-file','--is-x86_64-efi',output)
    if output.read_bytes().count(b'00000000-0000-0000-0000-000000000000')!=int(sbat is None):
        raise ValueError('Missing or ambiguous ESP pairing field')


COMMON_SOURCES = ("Brand.cs", "IsoPage.cs", "Storage.cs", "Firmware.cs", "Migration.cs")
NATIVE_SOURCES = COMMON_SOURCES + ("NativeApp.cs", "IsoShell.cs", "Readiness.cs", "Native.cs")
PROFILE_SOURCES = ("ProtectedSetup.cs", "OwnerRequest.cs", "MintSlots.cs", "MintSession.cs",
                   "MintImageAccess.cs", "MintMenu.cs", "BootProfile.cs", "SecurePage.cs", "NativeProfile.cs")
PREVIEW_SOURCES = COMMON_SOURCES + ("Planner.cs", "ManagePage.cs", "Management.cs", "Capacity.cs", "MintMedia.cs")


def windows(src, dest, tmp, kit=None, hardware_trial=False, iso_guest=None, native_kernel=None, restart_trial=False):
    if restart_trial and (not native_kernel or hardware_trial or iso_guest or kit):
        raise ValueError('The restart trial requires a standalone native conversion kernel')
    base = tmp / "windows"
    base.mkdir()
    for name, source in WINDOWS_FILES.items():
        shutil.copyfile(src / source, base / name)
    sources = NATIVE_SOURCES if native_kernel else PREVIEW_SOURCES
    if native_kernel:
        sources += ("RestartRequest.cs",)
        if not restart_trial:
            sources += PROFILE_SOURCES
    for name in (*sources, "Setup.cs", "Planner.wxs"):
        shutil.copyfile(src / "installer" / name, base / name)
    (base / "Version.cs").write_text(f"""using System.Reflection;
[assembly: AssemblyVersion("{MSI_VERSION}.0")]
[assembly: AssemblyFileVersion("{MSI_VERSION}.0")]
[assembly: AssemblyInformationalVersion("{VERSION}")]
[assembly: AssemblyProduct("Unsplit")]
[assembly: AssemblyCompany("syraxius")]
#if BOOTSTRAPPER
[assembly: AssemblyTitle("Unsplit Setup")]
[assembly: AssemblyDescription("Install, repair or uninstall the Unsplit management app")]
#else
[assembly: AssemblyTitle("Unsplit")]
[assembly: AssemblyDescription("Manage Linux alongside Windows")]
#endif
""")
    icons(src / "installer/unsplit.svg", base / "unsplit.ico")
    # Mono's implementation includes overloads missing in .NET Framework on Windows.
    # Always compile against the reference assemblies, including for private builds.
    compiler = ("mcs", "-sdk:4.7.2", "-win32icon:unsplit.ico", "-warnaserror", "-optimize+", "-platform:x64", "-target:winexe",
                "-r:System.Windows.Forms", "-r:System.Drawing", "Version.cs")
    if native_kernel:
        (base/"iso-vm.py").write_text(windows_launcher(src))
    else:
        shutil.copyfile(src / "installer/iso/vm.py", base / "iso-vm.py")
    resources = ["-resource:iso-vm.py,iso-vm.py"]
    if native_kernel:
        if iso_guest or kit:
            raise ValueError('Choose a standalone native build without a lab guest or migration kit.')
        iso_guest=tmp/'native-guest'
        native_package(base/'Planner.wxs')
        pins = json.loads((src/'installer/iso/catalog.json').read_text())
        if not pins or any(not re.fullmatch(r'[a-zA-Z0-9+_.-]+[.]iso', name) or
                           not re.fullmatch('[a-f0-9]{64}', value) for name, value in pins.items()):
            raise ValueError('Invalid ISO catalog')
        (base/'checksums').write_text(''.join(f'{name} {value}\n' for name, value in sorted(pins.items())))
        resources += ['-resource:checksums,checksums']
        run(sys.executable,'-B',src/'installer/iso/build_guest.py',iso_guest,native_kernel,'--native',
            *(['--restart-trial'] if restart_trial else []))
        config=src/'installer/iso/native.cfg'
        if not restart_trial:
            # Power mode is detected by the installed app. Keep the one-shot
            # menu and converter coupled and outside the permanent EFI tree.
            once=tmp/'restart-guest'
            run(sys.executable,'-B',src/'installer/iso/build_guest.py',once,native_kernel,
                '--native','--restart-trial')
            (base/'iso-restart.py').write_text(copy_launcher((base/'iso-vm.py').read_text(),once))
            secure=tmp/'secure-guest'
            run(sys.executable,'-B',src/'installer/iso/build_guest.py',secure,native_kernel,
                '--native','--protected')
            (base/'iso-secure.py').write_text(copy_launcher((base/'iso-vm.py').read_text(),secure))
            resources.append('-resource:iso-secure.py,iso-secure.py')
            temp_cfg=base/'restart.cfg'
            temp_cfg.write_bytes(b'set us_restart_only=yes\n'+config.read_bytes().replace(
                b'/EFI/UnsplitOS',b'/EFI/UnsplitRestart'))
            native_menu(temp_cfg,base/'restart.efi')
            resources += ['-define:POWER_AWARE,SIGNED_PROFILES,OWNER_KEY','-resource:restart.efi,restart.efi',
                          '-resource:iso-restart.py,iso-restart.py']
        if restart_trial:
            resources.append('-define:RESTART_TRIAL')
            # A distinct menu digest prevents either build from adopting the
            # other's EFI directory. No persistent OS selection in this profile.
            trial=base/'restart.cfg'
            trial.write_bytes(b'set us_restart_only=yes\n'+config.read_bytes())
            config=trial
        native_menu(config,base/'native.efi')
        resources += ['-define:NATIVE_ISO','-resource:native.efi,native.efi']
    if iso_guest:
        (base/'iso-copy.py').write_text(copy_launcher((base/'iso-vm.py').read_text(),iso_guest))
        resources.append("-resource:iso-copy.py,iso-copy.py")
        if not native_kernel:
            resources.append("-define:ISO_COPY_LAB")
    if hardware_trial:
        if not kit:
            raise ValueError("hardware trials require a private machine pairing")
        resources.append("-define:HARDWARE_TRIAL")
    if kit:
        shutil.copyfile(src / "installer/Reclaim.ps1", base / "Reclaim.ps1")
        resources.append("-resource:Reclaim.ps1,Reclaim.ps1")
        names = ("mint-09d.efi", "unsplitx64.efi", "settings.env")
        for name in (*names, "pair.txt"):
            if (kit / name).is_symlink() or not (kit / name).is_file():
                raise ValueError("missing private resource")
            shutil.copyfile(kit / name, base / name)
            alias = "mint-v19.efi" if name == names[0] else name
            resources.append(f"-resource:{name},{alias}")
        fields = (base / "pair.txt").read_text().splitlines()
        if len(fields) != 7 or fields[0] != "paired-v2" or fields[4:] != [sha(base / n) for n in names]:
            raise ValueError("invalid pair or changed boot files")
        spec = importlib.util.spec_from_file_location("firstboot", src / "installer/firstboot.py")
        firstboot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(firstboot)
        normal = base / "unsplitx64.efi"
        seed = normal.read_bytes()
        capacity = (kit / "capacity.txt").read_text().splitlines()
        if capacity[:1] != ["shared-v1"] or len(capacity) not in (1,3) or seed.count(fields[4].encode()) != 1:
            raise ValueError("Use a trusted capacity-enabled migration kit")
        if len(capacity)==3:
            legacy = seed.replace(fields[4].encode(), capacity[1].encode())
            if hashlib.sha256(legacy).hexdigest()!=capacity[2]:
                raise ValueError("wrong previous menu")
            (base / "legacy.txt").write_text(capacity[1]+"\n"+hashlib.sha256(firstboot.regular(legacy)).hexdigest()+"\n")
            resources.append("-resource:legacy.txt,legacy.txt")
        updated = firstboot.regular(seed).replace(b"mint-09d.efi",b"mint-v19.efi")
        if (kit / "refresh.txt").exists():
            prior = (kit / "refresh.txt").read_text().splitlines()
            if (len(prior)!=3 or prior[2] not in ("mint-cap.efi","mint-v18.efi")
                    or any(not re.fullmatch("[0-9a-f]{64}", h) for h in prior[:2])):
                raise ValueError("invalid shared predecessor")
            older = seed.replace(fields[4].encode(), prior[0].encode())
            if hashlib.sha256(older).hexdigest()!=prior[1]:
                raise ValueError("unrecognized shared menu")
            installed = firstboot.regular(older).replace(b"mint-09d.efi",prior[2].encode())
            (base / "refresh.txt").write_text(prior[0]+"\n"+hashlib.sha256(installed).hexdigest()+"\n"+prior[2]+"\n")
            resources.append("-resource:refresh.txt,refresh.txt")
        # Only this paired predecessor can be upgraded on an existing ESP.
        (base / "menu-seed.sha256").write_bytes((capacity[2] if len(capacity)==3 else fields[5]).encode("ascii"))
        resources.append("-resource:menu-seed.sha256,menu-seed.sha256")
        (base / "regular.cfg").write_bytes(firstboot.member(updated, "menu.cfg")[1])
        run("grub-script-check", base / "regular.cfg")
        normal.write_bytes(updated)
        run("grub-file", "--is-x86_64-efi", normal)
        fields[5] = sha(normal)
        # A fresh deployment uses the current defaults. Updating the boot
        # menu never replaces the live preferences file.
        from diagnostic.standalone import DEFAULTS
        run("grub-editenv", base / "settings.env", "create")
        run("grub-editenv", base / "settings.env", "set", *DEFAULTS)
        fields[6] = sha(base / "settings.env")
        temporary = firstboot.launcher(seed).replace(b"mint-09d.efi",b"mint-v19.efi")
        (base / "migratex64.efi").write_bytes(temporary)
        (base / "migration.cfg").write_bytes(firstboot.member(temporary, "menu.cfg")[1])
        run("grub-script-check", base / "migration.cfg")
        run("grub-file", "--is-x86_64-efi", base / "migratex64.efi")
        resources.append("-resource:migratex64.efi,migratex64.efi")
        (base / "pair.txt").write_text("\n".join(fields+[sha(base / "migratex64.efi")])+"\n")
    run(*compiler, "-r:System.Net.Http", "-r:System.Management", "-out:Unsplit.exe", *resources,
        *sources, cwd=base)
    if restart_trial:
        # Never give a qualification build the release MSI identity.
        shutil.copyfile(base/'Unsplit.exe',dest/RESTART_APP)
        return
    run("wixl", "-a", "x64", "-D", "ProductId=" + (NATIVE_PRODUCT if native_kernel else PRODUCT), "-D", "MsiVersion=" + MSI_VERSION,
        "-o", "Unsplit.msi", "Planner.wxs", cwd=base)
    # wixl leaves the PE version blank. Windows can then skip the app as an
    # apparent downgrade and remove its predecessor in the same transaction.
    # Start the MSI transaction before removing the prior build so a failed
    # upgrade can roll back. wixl schedules removal before InstallInitialize.
    run("msibuild", "Unsplit.msi", "-q",
        f"UPDATE `File` SET `Version`='{MSI_VERSION}.0' WHERE `File`='Planner'",
        "UPDATE `InstallExecuteSequence` SET `Sequence`=1501 WHERE `Action`='RemoveExistingProducts'", cwd=base)
    digest = sha(base / "Unsplit.msi")
    product_code = NATIVE_PRODUCT if native_kernel else PRODUCT
    (base / "Package.cs").write_text('static class Package { public const string Hash = "' + digest +
                                   '"; public const string ProductCode = "{' + product_code + '}"; }')
    defines = ["-define:NATIVE_ISO"] if native_kernel else ["-define:PAIRED"] if kit else []
    run(*compiler, *defines, "-define:BOOTSTRAPPER", "-resource:Unsplit.msi,Unsplit.msi", "-out:" + str(dest / SETUP),
        "Brand.cs", "Setup.cs", "Package.cs", cwd=base)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output, kit=None, hardware_trial=False, iso_guest=None, native_kernel=None, restart_trial=False):
    output = Path(output).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    # Build the installer from the same allowlisted bytes as the source ZIP.
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        tmp = Path(work).resolve()
        dest = tmp / "assets"
        archive = release.build(dest)
        with ZipFile(archive) as package:
            package.extractall(tmp)
        src = tmp / PREFIX
        windows(src, dest, tmp, kit, hardware_trial, iso_guest, native_kernel, restart_trial)
        (dest / "SHA256SUMS").write_text("".join(
            f"{sha(path)}  {path.name}\n" for path in sorted(dest.iterdir())))
        output.mkdir(mode=0o700 if kit or iso_guest or restart_trial else 0o755)
        for path in dest.iterdir():
            with (output / path.name).open("xb") as file:
                file.write(path.read_bytes())
    print("Wrote", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--migration-kit", type=Path, help="embed a trusted, machine-specific kit. NEVER publish that installer.")
    parser.add_argument("--iso-guest", type=Path, help="private lab only, embed a trusted local VM conversion guest")
    parser.add_argument("--native-iso-kernel", type=Path, help="build experimental native installer with this local conversion kernel and matching modules")
    parser.add_argument("--hardware-trial", action="store_true", help="private paired lab only, enable first physical relocation testing")
    parser.add_argument("--restart-trial", action="store_true", help="private one-shot qualification app for unencrypted Windows")
    args = parser.parse_args()
    build(args.output, args.migration_kit, args.hardware_trial, args.iso_guest, args.native_iso_kernel, args.restart_trial)
