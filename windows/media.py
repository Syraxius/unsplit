"""Prepare copies of the pinned evaluation media inside the temporary lab."""
from pathlib import Path
import shutil
import struct
import subprocess

import hivex

from build import HERE
from fixture import require


def run(*args, script=None):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, text=True, input=script)


def extract(iso, *, keep_install=False):
    run("7z", "x", "-omedia", iso, "efi/*", "boot/*", "bootmgr*",
        "sources/boot.wim", "sources/install.wim")
    run("wimextract", "media/sources/install.wim", "1",
        "/Windows/System32/Recovery/Winre.wim", "--dest-dir=media")
    if not keep_install:
        Path("media/sources/install.wim").unlink()


def node(hive, path):
    key = hive.root()
    for component in path.split("/"):
        key = hive.node_get_child(key, component)
        require(key, f"missing registry path {path}")
    return key


def value(hive, key, name, kind, data):
    if kind in (1, 2, 7):
        data = (data + "\0").encode("utf-16le")
    elif kind == 4:
        data = struct.pack("<I", data)
    hive.node_set_value(key, dict(key=name, t=kind, value=data))


def register(stage):
    # The pinned media uses this OS loader object. 16000049 is TestSigning.
    bcd = stage / "efi/microsoft/boot/bcd"
    boot = hivex.Hivex(str(bcd), write=True)
    elements = node(boot, "Objects/{7619dcc9-fafe-11d9-b411-000476eba25f}/Elements")
    option = boot.node_add_child(elements, "16000049")
    value(boot, option, "Element", 3, b"\x01")
    boot.commit(str(stage / "test.bcd"))
    (stage / "test.bcd").replace(bcd)

    register_filter(stage)


def register_filter(stage):
    system = hivex.Hivex(str(stage / "SYSTEM"), write=True)
    services = node(system, "ControlSet001/Services")
    driver = system.node_add_child(services, "unsplit")
    for field, number in [("Start", 0), ("Type", 1), ("ErrorControl", 1)]:
        value(system, driver, field, 4, number)
    value(system, driver, "ImagePath", 2, r"System32\drivers\unsplit.sys")
    value(system, driver, "Group", 1, "SCSI Class")
    disks = node(system, "ControlSet001/Control/Class/{4D36E967-E325-11CE-BFC1-08002BE10318}")
    kind, old = system.value_value(system.node_get_value(disks, "LowerFilters"))
    require(kind == 7 and old.endswith(bytes(4)), "invalid LowerFilters")
    value(system, disks, "LowerFilters", 7, old.decode("utf-16le")[:-1] + "unsplit\0")
    system.commit(str(stage / "updated.hive"))


def startup_script(mode, startup_file=None, *, desktop=False):
    script = "prepare.cmd" if mode == "prepare" else "start.cmd"
    startup = (startup_file or HERE / script).read_text().replace("@MODE@", mode)
    # The flat WinPE image requires the PE loader option. A full installation
    # boots with the default Windows loader settings plus test signing.
    options = r"""bcdedit /store S:\EFI\Microsoft\Boot\BCD /set {default} winpe yes >>%out% 2>&1
if errorlevel 1 goto report
"""
    deploy = (HERE / "native/deploy.cmd").read_text() if desktop else ""
    return startup.replace("@DEPLOY@\n", deploy).replace("@WINPE_OPTIONS@\n", "" if desktop else options)


def usb(mode, *, startup_file=None, desktop=False):
    stage = Path(mode)
    stage.mkdir()
    for folder in ("boot", "efi"):
        shutil.copytree(Path("media") / folder, stage / folder)
    for name in ("bootmgr", "bootmgr.efi"):
        shutil.copyfile(Path("media") / name, stage / name)
    (stage / "sources").mkdir()
    wim = stage / "sources/boot.wim"
    recovery = mode == "readback"
    index = "1" if recovery else "2"
    shutil.copyfile("media/Winre.wim" if recovery else "media/sources/boot.wim", wim)
    (stage / "UNSPLIT.TAG").touch()
    startup = startup_script(mode, startup_file, desktop=desktop)
    (stage / "start.cmd").write_text(startup, newline="\r\n")
    (stage / "winpeshl.ini").write_text(
        "[LaunchApps]\n%SYSTEMROOT%\\System32\\cmd.exe, /c X:\\Windows\\System32\\startlab.cmd\n",
        newline="\r\n")
    updates = [
        f"add {stage}/winpeshl.ini /Windows/System32/winpeshl.ini",
        f"add {stage}/start.cmd /Windows/System32/startlab.cmd",
        "add check.exe /Windows/System32/check.exe"
    ]
    if mode != "control":
        run("wimextract", wim, index, "/Windows/System32/config/SYSTEM", f"--dest-dir={stage}")
        register(stage)
        updates += [f"add {stage}/updated.hive /Windows/System32/config/SYSTEM",
                    "add unsplit.sys /Windows/System32/drivers/unsplit.sys"]
    run("wimupdate", wim, index, script="\n".join(updates) + "\n")
    image = stage / "usb.raw"
    run("mkfs.fat", "-F32", "-n", "UNSPLITPE", "-C", image, str((6 if desktop else 1) * 1048576))
    files = ["boot", "bootmgr", "bootmgr.efi", "efi", "sources", "UNSPLIT.TAG"]
    run("mcopy", "-i", image, "-s", *(stage / name for name in files), "::/")
    return image
