"""Check the exact release, embedded MSI, Windows app, disk estimates and media handling."""
import argparse
import ast
import base64
import gzip
import hashlib
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as b
import live_lab


def require(value, message):
    if not value:
        raise ValueError(message)


def output(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs)


def inventory(folder, expected):
    actual = set()
    for file in folder.rglob("*"):
        require(not file.is_symlink(), "unexpected installed symlink")
        if not file.is_dir():
            require(file.is_file() and not file.stat().st_mode & 0o6000, "unsafe installed file")
            actual.add(file.relative_to(folder).as_posix())
    require(actual == expected, f"unexpected package contents {actual ^ expected}")


def native_resources(app, work, restart_trial=False):
    tests = work / "NativeTests.exe"
    b.run("mcs", "-sdk:4.7.2", "-warnaserror", "-r:System.Net.Http", "-r:System.Management", "-r:System.Windows.Forms", "-r:System.Drawing",
          "-out:" + str(tests), b.ROOT / "tests/NativeTests.cs",
          *(b.ROOT / ("installer/" + name + ".cs") for name in ("Storage","MintMedia","Firmware","Migration","Management","Capacity","Native","Brand","RestartRequest","ProtectedSetup")))
    b.run("mono", tests, cwd=work, timeout=30)
    b.run("mono", tests, "--extract" if restart_trial else "--extract-dual", app / "Unsplit.exe", work, cwd=work, timeout=30)
    verify_path(work, restart_trial, False)
    if not restart_trial:
        verify_path(work, True, True)
        verify_guest(work / "iso-secure.py",False,True)


def verify_path(work, restart_trial, power):
    efi = work / ("restart.efi" if power else "native.efi")
    b.run("grub-file", "--is-x86_64-efi", efi)
    require(efi.read_bytes().count(b'00000000-0000-0000-0000-000000000000') == 1 and
            (b.ROOT / "installer/iso/native.cfg").read_bytes().replace(
                b'/EFI/UnsplitOS', b'/EFI/UnsplitRestart' if power else b'/EFI/UnsplitOS') in efi.read_bytes(), "incorrect native menu")
    from diagnostic import standalone
    image = efi.read_bytes()
    require((b"set us_restart_only=yes\n" in image) == restart_trial, "incorrect restart menu policy")
    require(standalone.firmware_display(settle=True, repaint=True).encode() in image, "incorrect display setup")
    for item in ("us_splash_result", "us_width", "us_repaint", "fonts/unicode.pf2", "focus_c.png",
                 "back.png", "clear.png", "display.cfg",
                 *(f"theme-{size}.txt" for size in standalone.FONT_SIZES)):
        require(item.encode() in image, f"missing boot display resource {item}")
    require(all(name not in image for name in (b"windows.png", b"linux.png", b"mint.png")),
            "unexpected OS transition artwork")
    verify_guest(work / ("iso-restart.py" if power else "iso-copy.py"),restart_trial)


def verify_guest(path,restart_trial,protected=False):
    launcher = path.read_text()
    before, after = b.windows_launcher(b.ROOT).split("COPY_GUEST = None")
    prefix = before + "COPY_GUEST = "
    require(launcher.startswith(prefix) and launcher.endswith(after), "native launcher mismatch")
    payload = ast.literal_eval(launcher[len(prefix):-len(after)])
    require(set(payload) == {"vmlinuz","initrd"}, "unexpected guest payloads")
    for name, encoded in payload.items():
        data = base64.b64decode(encoded,validate=True)
        require(1024**2 <= len(data) <= 64*1024**2, "conversion guest size")
        require(data[514:518] == b"HdrS" if name == "vmlinuz" else data.startswith(b"\x1f\x8b"), name)
    guest = gzip.decompress(base64.b64decode(payload["initrd"]))
    require((b"protected-drivers\x00" in guest)==protected,"incorrect storage driver set")
    for component in (b"native/restart-only", b"native/bin/restart-header", b"native/bin/restart-check",
                      b"native/lib/x86_64-linux-gnu/libhivex.so.0", b"native/lib/gconv/UTF-16.so"):
        require((component + b"\x00" in guest) == restart_trial, f"incorrect restart payload {component!r}")
    for marker in (b"unsplit-trial", b"PASS 09 -", b"UNSPLIT 09    ", b"UNSPLIT-NATIVE $new_uuid",
                   b"Photograph this screen", b"tee /run/unsplit-capacity", b"local-rtc-zone"):
        require(marker not in guest, f"development text in native guest: {marker!r}")
    for marker in (b"STOP 09 shutdown", b"UNSPLIT-STOP", b"UNSPLIT-VERIFIED", b"/bin/e2fsck -fn",
                   b"stop09-$id.txt", b"/run/unsplit-capacity", b"Closing Linux"):
        require(marker in guest, f"missing native safeguard: {marker!r}")
    print("PASS standalone native launcher, guest checks and EFI template")
    return payload


def native_ui(app, work, restart_trial=False):
    binary = app/"Unsplit.exe"
    exe = binary.read_bytes()
    require(b"RestartRequest\x00" in exe, "missing Windows restart policy")
    require(("--native-restart-stage".encode("utf-16le") in exe) != restart_trial, "incorrect power mode")
    for command in ("--self-test", "--check-windows", "--check-capacity", "--enable-capacity",
                    "--reclaim-trial", "--manage-mint", "--migration-review", "--update-menu",
                    "--check-menu-update", "Boot Linux once?", "Boot once?", "Setup copies", "Preparing Linux",
                    "Use an offline installer with EFI", "Missing original Mint loader."):
        require(command.encode("utf-16le") not in exe, "unexpected native command " + command)
    for args in (["--self-test"], ["--reclaim-trial"], ["--resume-native", "not-an-id"]):
        result=subprocess.run(["mono", binary, *args], cwd=work, timeout=10)
        require(result.returncode == 87, "unexpected command reached the app")
    launcher=(work/"iso-vm.py").read_text()
    require(launcher == b.windows_launcher(b.ROOT), "incorrect Windows launcher")
    for flag in ("--copy", "--list", "--guest", "offline-qualification", "vendor_test", "smoke(", "convert_open("):
        require(flag not in launcher, "qualification option in Windows launcher")
    pins=json.loads((b.ROOT/"installer/iso/catalog.json").read_text())
    require((work/"checksums").read_text() == "".join(f"{k} {v}\n" for k,v in sorted(pins.items())),
            "incorrect installer checksums")
    # Exercise the same screens without shipping a self-test or simulated inventory.
    ui = work/"NativeUiTests.exe"
    b.run("mcs", "-sdk:4.7.2", "-warnaserror", "-r:System.Net.Http", "-r:System.Management",
          "-r:System.Windows.Forms", "-r:System.Drawing", "-main:NativeUiTests",
          "-define:NATIVE_ISO,UI_TESTS", "-resource:checksums,checksums", "-out:" + str(ui),
          "-define:RESTART_TRIAL" if restart_trial else "-define:POWER_AWARE,SIGNED_PROFILES,OWNER_KEY",
          b.ROOT/"installer/RestartRequest.cs",
          *(b.ROOT/"installer"/n for n in (() if restart_trial else b.PROFILE_SOURCES)),
          b.ROOT/"tests/NativeUiTests.cs", *(b.ROOT/"installer"/name for name in b.NATIVE_SOURCES), cwd=work)
    b.run("xvfb-run", "-a", "mono", ui, cwd=work, timeout=30)
    print("PASS native UI, catalog and exclusion of development commands")


def windows(folder, work, iso, kit=None, hardware_trial=False, native_iso=False):
    setup = folder / b.SETUP
    # Extract the embedded package without asking Windows Installer to install it.
    b.run("mono", setup, "--extract", cwd=work, timeout=15)
    package = work / "Unsplit.msi"

    def table(name):
        # Binary tables also write their streams into the working directory.
        return [line.split("\t") for line in output("msiinfo", "export", package, name, cwd=work).splitlines()[3:] if line]
    props = dict(table("Property"))
    product = b.NATIVE_PRODUCT if native_iso else b.PRODUCT
    name = "Unsplit" if native_iso else "Unsplit Preview"
    directory = "Unsplit" if native_iso else "Unsplit Planner"
    require(props["ProductVersion"] == b.MSI_VERSION and props["ProductCode"] == "{"+product+"}"
            and props["ALLUSERS"] == "1", "MSI product")
    require(props["Manufacturer"] == "syraxius" and props.get("ARPNOMODIFY") == "1"
            and props.get("ARPNOREPAIR") == "1" and "ARPNOREMOVE" not in props
            and "ARPSYSTEMCOMPONENT" not in props, "Installed apps visibility and removal")
    require(props.get("ARPPRODUCTICON") == "Unsplit.ico"
            and table("Icon") == [["Unsplit.ico","Icon.Unsplit.ico"]], "Installed apps icon")
    require([row[1:] for row in table("Registry") if row[0] == "AppsIcon"] == [[
            "2",r"Software\Microsoft\Windows\CurrentVersion\Uninstall\[ProductCode]",
            "DisplayIcon","[#Planner],0","Launch"]], "Installed apps executable icon")
    icon = work / "expected.ico"
    b.icons(b.ROOT / "installer/unsplit.svg", icon)
    require(subprocess.check_output(["msiinfo","extract",package,"Icon.Unsplit.ico"]) == icon.read_bytes(),
            "Windows Installer icon differs from the app")
    require(props["ProductCode"].encode("utf-16le") in setup.read_bytes(), "Setup must manage this MSI product")
    sequence = {row[0]:int(row[2]) for row in table("InstallExecuteSequence")}
    require(sequence["RemoveExistingProducts"] == sequence["InstallInitialize"]+1,
            "Major upgrades must remove the old version inside the MSI transaction")
    for args in (["/repair","/uninstall"],["/uninstall","/unknown"],["/quiet","/quiet"]):
        require(subprocess.run(["mono",setup,*args],cwd=work,timeout=10).returncode == 87,
                "ambiguous maintenance action")
    if native_iso:
        require(props["ProductName"] == "Unsplit" and
                ["UnsplitMenu","ProgramMenuFolder","Unsplit"] in table("Directory"), "Start menu name")
        require(table("RemoveFile") == [["RemoveUnsplitMenu","Launch","","UnsplitMenu","2"]],
                "Uninstall must remove only the empty app shortcut folder")
        require(props["UpgradeCode"] != "{DB4BB0DA-DFC0-46EB-80EF-7A6BFF28B475}" and
                any(row[2]==r"Software\Unsplit\ISO" for row in table("Registry")), "ISO installer separation")
    require([row[4] for row in table("File") if row[0] == "Planner"] == [b.MSI_VERSION + ".0"],
            "Windows needs the installed executable version for upgrades")
    if "CustomAction" in output("msiinfo", "tables", package).splitlines():
        require(not table("CustomAction"), "MSI custom actions")
    shortcuts = table("Shortcut")
    require(len(shortcuts) == 1 and shortcuts[0][1] == ("UnsplitMenu" if native_iso else "ProgramMenuFolder") and shortcuts[0][2] == name
            and shortcuts[0][4] == "[#Planner]", "Start menu target")
    require(any(row[:2] == ["APP", "ProgramFiles64Folder"] for row in table("Directory")), "MSI destination")
    tree = work / "windows"
    tree.mkdir()
    output("msiextract", "-C", tree, package)
    names = set(b.WINDOWS_FILES) | {"Unsplit.exe"}
    inventory(tree, {directory + "/" + file for file in names})
    app = tree / directory
    exe = (app / "Unsplit.exe").read_bytes()
    require(("--native-stage".encode("utf-16le") in exe) == native_iso, "incorrect native installer mode")
    require(not native_iso or not (kit or hardware_trial), "native ISO and paired kits are separate builds")
    require(("--reclaim-trial".encode("utf-16le") in exe) == hardware_trial, "incorrect hardware trial mode")
    if hardware_trial:
        require(kit is not None, "trial must be paired")
        for stdin in (b"", b"ERASE ORIGINAL MINT\n", b"FIRST PHYSICAL TEST - I ACCEPT LOSS OF THIS PC AND OEM RECOVERY\n"):
            result = subprocess.run(["mono", app / "Unsplit.exe", "--reclaim-trial"], input=stdin,
                                    stdout=subprocess.PIPE, cwd=work, timeout=10)
            require(result.returncode == 21 and not result.stdout, "incomplete confirmation reached the disk review")
        print("PASS private trial rejects incomplete or out-of-order acknowledgments")
    if kit:
        import firstboot
        original = (kit / "unsplitx64.efi").read_bytes()
        fields = (kit / "pair.txt").read_text().splitlines()
        require(len(fields) == 7 and fields[0] == "paired-v2" and fields[4:] == [
            b.sha(kit / name) for name in ("mint-09d.efi", "unsplitx64.efi", "settings.env")
        ], "changed private kit")
        regular = firstboot.regular(original).replace(b"mint-09d.efi",b"mint-v19.efi")
        launcher = firstboot.launcher(original).replace(b"mint-09d.efi",b"mint-v19.efi")
        for menu in (regular,launcher):
            require(menu in exe and b"mint-v19.efi" in firstboot.member(menu,"menu.cfg")[1] and
                    fields[4].encode() in firstboot.member(menu,"mint.sha256")[1] and
                    b"mint-v19.efi" in firstboot.member(menu,"mint.sha256")[1],"wrong capacity path")
        capacity = (kit/"capacity.txt").read_text().splitlines()
        if (kit/"refresh.txt").is_file():
            old, seed_hash, old_name = (kit/"refresh.txt").read_text().splitlines()
            seed = original.replace(fields[4].encode(),old.encode())
            predecessor = firstboot.regular(seed).replace(b"mint-09d.efi",old_name.encode())
            require(old_name in ("mint-cap.efi","mint-v18.efi") and hashlib.sha256(seed).hexdigest()==seed_hash and
                    (old+"\n"+hashlib.sha256(predecessor).hexdigest()+"\n"+old_name+"\n").encode() in exe,
                    "wrong installed predecessor")
        require((capacity[2] if len(capacity)==3 else fields[5]).encode("ascii") in exe, "missing paired predecessor digest")
        fields[5] = hashlib.sha256(regular).hexdigest()
        from diagnostic.standalone import DEFAULTS
        env = work / "settings.env"
        b.run("grub-editenv", env, "create")
        b.run("grub-editenv", env, "set", *DEFAULTS)
        require(env.read_bytes() in exe, "incorrect initial menu preferences")
        fields[6] = b.sha(env)
        fields.append(hashlib.sha256(launcher).hexdigest())
        require(("\n".join(fields) + "\n").encode("ascii") in exe, "wrong installed pairing")
        require(launcher in exe, "wrong temporary migration launcher")
        require((kit / "mint-09d.efi").read_bytes() in exe, "wrong private boot resource")
        require((b.ROOT / "installer/Reclaim.ps1").read_bytes() in exe, "missing recovery adapter")
        print("PASS private payloads match the requested kit. Do not publish.")
    elif native_iso:
        require(b"paired-v2\n" not in exe and len(exe)<192*1024**2, "unexpected paired payload")
        native_resources(app, work)
    else:
        require(b"paired-v2\n" not in exe and len(exe) < 2 * 1024 * 1024,
                "unexpected private payload. Verify private builds with --migration-kit")
    for name, src in b.WINDOWS_FILES.items():
        require((app / name).read_bytes() == (b.ROOT / src).read_bytes(), name)
    if native_iso:
        native_ui(app, work)
    else:
        b.run("xvfb-run", "-a", "mono", app / "Unsplit.exe", "--self-test", cwd=work, timeout=20)
    print("PASS MSI metadata, payload and shortcut under Mono")
    tests = work / "WindowsTests.exe"
    b.run("mcs", "-sdk:4.7.2", "-warnaserror", "-r:System.Net.Http", "-r:System.Management",
          "-out:" + str(tests), b.ROOT / "tests/WindowsTests.cs",
          b.ROOT / "installer/Storage.cs", b.ROOT / "installer/MintMedia.cs")
    b.run("mono", tests, cwd=work, timeout=50)
    migration = work / "MigrationTests.exe"
    b.run("mcs", "-sdk:4.7.2", "-warnaserror", "-r:System.Net.Http", "-r:System.Management", "-r:System.Windows.Forms", "-r:System.Drawing",
          "-out:" + str(migration), b.ROOT / "tests/MigrationTests.cs",
          *(b.ROOT / ("installer/" + name + ".cs") for name in ("Storage","MintMedia","Firmware","Migration","Management","Capacity")))
    b.run("mono", migration, cwd=work, timeout=30)
    for size in (1024, 4096):
        image = work / ("ext4-" + str(size))
        with image.open("xb") as file:
            file.truncate(128 * 1024 ** 2)
        b.run("mke2fs", "-q", "-F", "-t", "ext4", "-b", str(size), image)
        stats = output("dumpe2fs", "-h", image, stderr=subprocess.DEVNULL, env={"LC_ALL":"C","PATH":"/usr/sbin:/usr/bin:/sbin:/bin"})
        fields = {line.split(":",1)[0]: line.split(":",1)[1].strip() for line in stats.splitlines() if ":" in line}
        blocks = int(fields["Block count"]) - int(fields["Free blocks"])
        inodes = int(fields["Inode count"]) - int(fields["Free inodes"])
        require(output("mono", tests, "--ext4", image).strip() == f"{blocks*size} {inodes}", "ext4 usage mismatch")
    print("PASS ext4 counters agree with e2fsprogs on 1 KiB and 4 KiB block images")
    if iso is not None:
        b.run("mono", tests, "--iso", iso, cwd=work, timeout=300)
    print("PASS Windows planning, image inspection and media tests")


def verify(folder, iso=None, kit=None, hardware_trial=False, native_iso=False, restart_trial=False):
    if restart_trial and (iso or kit or hardware_trial or native_iso):
        raise ValueError("Verify the standalone restart trial separately")
    folder = folder.resolve()
    media_source = (b.ROOT / "installer/MintMedia.cs").read_text()
    for value in (live_lab.NAME, live_lab.SHA, str(live_lab.SIZE)):
        require(value in media_source, "Windows and VM Mint pins differ")
    source = b.PREFIX + ".zip"
    expected = {source, source + ".sha256", b.RESTART_APP if restart_trial else b.SETUP}
    inventory(folder, expected | {"SHA256SUMS"})
    hashes = {name: b.sha(folder / name) + "  " + name + "\n" for name in expected}
    require((folder / "SHA256SUMS").read_text() == "".join(hashes[k] for k in sorted(hashes)),
            "release checksum mismatch")
    require((folder / (source + ".sha256")).read_text() == hashes[source], "source checksum mismatch")
    with ZipFile(folder / source) as z:
        require(z.namelist() == [b.PREFIX + "/" + p for p in b.release.manifest()], "source inventory")
        for p in b.release.manifest():
            require(z.read(b.PREFIX + "/" + p) == b.release.checked_source(b.ROOT, p), p)
    with tempfile.TemporaryDirectory() as tmp:
        if restart_trial:
            work = Path(tmp)
            shutil.copyfile(folder/b.RESTART_APP, work/"Unsplit.exe")
            native_resources(work, work, True)
            native_ui(work, work, True)
        else:
            windows(folder, Path(tmp), iso, kit, hardware_trial, native_iso)
    print("PASS release files, sources and checksums")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--migration-kit", type=Path, help="verify the private installer against this kit")
    parser.add_argument("--hardware-trial", action="store_true", help="require the private first-test build")
    parser.add_argument("--native-iso", action="store_true", help="require the standalone native ISO build")
    parser.add_argument("--mint-iso", type=Path, help="also verify a local official ISO using the Windows checker")
    parser.add_argument("--restart-trial", action="store_true", help="require the private one-shot app")
    args = parser.parse_args()
    verify(args.folder, args.mint_iso.resolve(strict=True) if args.mint_iso is not None else None,
           args.migration_kit, args.hardware_trial, args.native_iso, args.restart_trial)
