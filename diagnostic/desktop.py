"""Assemble a small, offline Ubuntu X11 session from pinned packages in a private lab."""
import hashlib
from pathlib import Path
import shutil
import subprocess

if __package__:
    from .build import checked
else:
    from build import checked

HERE = Path(__file__).resolve().parent
TOOLS = ("busybox timeout setpriv xkbcomp xterm icewm xdpyinfo xprop xset dbus-run-session dbus-daemon dbus-send "
         "dbus-uuidgen sha256sum").split()


def populate(folder, packages):
    raw, tree = folder / "packages", folder / "system"
    raw.mkdir()
    tree.mkdir(mode=0o755)
    # Only authenticated Ubuntu inputs. Never run maintainer scripts or guest binaries.
    for line in (HERE / "desktop.sha256").read_text().splitlines():
        digest, filename = line.split()
        data = checked(packages / filename, digest)
        subprocess.run(["dpkg-deb", "-x", "-", raw], input=data, check=True)
    for name in ("dev", "run", "sys", "proc", "home", "tmp", "var", "usr/bin", "usr/sbin",
                 "etc", "var/lib/dbus", "var/lib/xkb", "var/log"):
        (tree / name).mkdir(parents=True, exist_ok=True)
    for name in ("bin", "sbin", "lib", "lib64"):
        (tree / name).symlink_to("usr/" + name)
    for name in ("usr/lib/x86_64-linux-gnu", "usr/lib64", "usr/lib/xorg", "usr/share/icewm",
                 "usr/share/X11", "usr/share/fonts/truetype/dejavu", "usr/share/dbus-1",
                 "usr/share/fontconfig", "etc/fonts", "etc/X11/app-defaults"):
        shutil.copytree(raw / name, tree / name, symlinks=True)
    for name in TOOLS:
        shutil.copyfile(raw / "usr/bin" / name, tree / "usr/bin" / name)
        (tree / "usr/bin" / name).chmod(0o755)
    for name in ("sh cat grep id sleep sync readlink mkdir mount umount chown chmod mknod "
                 "rm ln tail setsid wc tr awk cut sed syslogd logger").split():
        (tree / "usr/bin" / name).symlink_to("busybox")
    (tree / "etc/os-release").write_bytes((raw / "usr/lib/os-release").read_bytes())
    (tree / "etc/passwd").write_text("root:x:0:0:root:/run:/bin/sh\n"
                                     "studio:x:1000:1000:Studio:/tmp/studio:/bin/sh\n")
    (tree / "etc/group").write_text("root:x:0:\nstudio:x:1000:\n")
    (tree / "etc/hosts").write_text("127.0.0.1 localhost unsplit\n")
    (tree / "etc/machine-id").symlink_to("/run/machine-id")
    (tree / "var/lib/dbus/machine-id").symlink_to("/run/machine-id")
    (tree / "var/run").symlink_to("/run")
    for source, target in (("desktop-init", "usr/sbin/init"), ("desktop-session", "usr/bin/session")):
        shutil.copyfile(HERE / source, tree / target)
        (tree / target).chmod(0o755)
    flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "cairo", "x11"], text=True)
    subprocess.run(["cc", "-O2", "-std=c11", "-Wall", "-Wextra", "-Werror", HERE / "studio.c",
                    "-o", tree / "usr/bin/studio", *flags.split(), "-lm"], check=True)
    # The drawing program runs under a different uid from the builder.
    for p in tree.rglob("*"):
        if not p.is_symlink():
            p.chmod(0o755 if p.is_dir() or p.stat().st_mode & 0o111 else 0o644)
    tree.chmod(0o755)
    return tree


def create(folder, packages, *, share=False):
    tree = populate(folder, packages)
    if share:
        (tree / "etc/shared-space").touch()
    image = folder / "desktop.ext4"
    with image.open("xb") as output:
        output.truncate(256 * 1024**2)
    subprocess.run(["mke2fs", "-q", "-t", "ext4", "-b", "4096", "-d", tree,
                    "-E", "nodiscard,lazy_itable_init=0,lazy_journal_init=0,root_owner=0:0",
                    image], check=True)
    subprocess.run(["e2fsck", "-fn", image], check=True)
    subprocess.run(["ntfscp", "blank.ntfs", image, "/desktop.ext4"], cwd=folder, check=True)
    with image.open("rb") as data:
        return hashlib.file_digest(data, "sha256").digest()
