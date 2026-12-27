"""Build the x64 lab filter and user-mode preflight with unmodified kit files."""
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
VERSION = "10.0.26100.0"


def unpack(archive):
    prefixes = tuple(f"c/Include/{VERSION}/{part}/" for part in ("km", "shared", "ucrt"))
    libraries = tuple(f"c/Lib/{VERSION}/km/x64/{name}.lib" for name in ("ntoskrnl", "hal"))
    with ZipFile(archive) as kit:
        for name in kit.namelist():
            if name in libraries or name.startswith(prefixes):
                kit.extract(name, "kit")


def headers():
    """Resolve case variants in WDK #includes on case-sensitive filesystems."""
    root = Path("kit/c/Include") / VERSION
    paths = [root / part for part in ("km", "km/crt", "shared", "ucrt")]
    includes = set()
    for path in paths:
        for header in path.glob("*.h"):
            includes.update(re.findall(r'^\s*#\s*include\s*[<"]([\w.]+)[">]',
                                       header.read_text("latin1"), re.M))
    for path in paths:
        names = {file.name.lower(): file.name for file in path.iterdir() if file.is_file()}
        for name in includes:
            if name.lower() in names and not (path / name).exists():
                (path / name).symlink_to(names[name.lower()])
    return [arg for path in paths for arg in ("-isystem", str(path))]


def build(sdk, wdk):
    unpack(sdk)
    unpack(wdk)
    lib = Path("kit/c/Lib") / VERSION / "km/x64"
    subprocess.run([
        "clang-18", "-target", "x86_64-pc-windows-msvc", "-fms-extensions",
        "-fms-compatibility-version=19.38", "-D_AMD64_", "-DAMD64", "-D_WIN64",
        "-D_WIN32_WINNT=0x0A00", "-DNTDDI_VERSION=0x0A00000C", "-D_KERNEL_MODE",
        "-ffreestanding", "-fno-stack-protector", "-mno-red-zone", "-fno-builtin",
        "-O2", *headers(), "-Wno-pragma-pack", "-Wno-ignored-attributes",
        "-Wno-unknown-pragmas", "-Wall", "-Werror", "-c", HERE / "filter.c",
        "-o", "filter.obj"
    ], check=True)
    subprocess.run([
        "lld-link-18", "/driver", "/subsystem:native", "/entry:DriverEntry",
        "/nodefaultlib", "/machine:x64", "/release", "/opt:ref", "/opt:icf",
        "/out:unsigned.sys", "filter.obj", lib / "ntoskrnl.lib", lib / "hal.lib"
    ], check=True)
    # The key lives only in this run's private temporary directory.
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
        "-subj", "/CN=Unsplit local QEMU test/", "-addext", "extendedKeyUsage=codeSigning",
        "-keyout", "key.pem", "-out", "cert.pem"
    ], check=True, stderr=subprocess.DEVNULL)
    subprocess.run([
        "osslsigncode", "sign", "-certs", "cert.pem", "-key", "key.pem", "-h", "sha256",
        "-in", "unsigned.sys", "-out", "unsplit.sys"
    ], check=True)
    Path("key.pem").unlink()
    subprocess.run([
        "x86_64-w64-mingw32-gcc-posix", "-std=c11", "-Wall", "-Werror", "-O2",
        HERE / "probe.c", "-o", "check.exe"
    ], check=True)
