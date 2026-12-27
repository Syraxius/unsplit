"""Create a private, single-machine migration pack from a trusted, paired GRUB/UKI build."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import uuid

from repack_shutdown import extract, manifest
from trial import HERE, KERNEL_SHA, RELEASE, digest
from verification_kit import observer, runtime

FILES = ("mint-09d.efi", "unsplitx64.efi", "settings.env")


def capacity(root, initrd=None):
    shutil.copyfile(HERE / "gpu-ready", root / "gpu-ready")
    if initrd:
        from mint_start import install
        install(root, initrd)
    shutil.copyfile(HERE / "capacity-init", root / "capacity")
    shutil.copy2(shutil.which("resize2fs") or "/usr/sbin/resize2fs", root / "bin/resize2fs")
    # resize2fs must see the mounted device to select online growth.
    mtab = root / "etc/mtab"
    if not mtab.is_symlink():
        mtab.symlink_to("/proc/self/mounts")
    if mtab.readlink() != Path("/proc/self/mounts"):
        raise ValueError("unexpected mount table")


def seal(root, old, base, efi, cmd):
    subprocess.run(["bash", "-eo", "pipefail", "-c",
                    "find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 | zstd -q -5 -o ../../packed"],
                   cwd=root, check=True)
    subprocess.run(["ukify", "build", "--config=/dev/null", "--no-sign-kernel",
                    "--stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub", "--linux", old / "linux",
                    "--initrd", base / "packed", "--uname", (old / "uname").read_text(),
                    "--cmdline", cmd, "--os-release", (old / "osrel").read_text(), "--output", efi],
                   check=True)
    check = extract(efi, base / "check")
    if manifest(check) != manifest(root) or digest(check.parent / "linux") != KERNEL_SHA:
        raise ValueError("UKI readback failed")


def upgrade(source, out, initrd=None, previous=None, previous_name="mint-cap.efi"):
    """Refresh a trusted v2 kit without changing any of the private pairing fields."""
    fields = (source / "pair.txt").read_text().splitlines()
    if (len(fields) != 7 or fields[0] != "paired-v2" or
            fields[4:] != [digest(source / name) for name in FILES]):
        raise ValueError("Invalid legacy kit")
    out.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        old = base / "old"
        root = extract(source / FILES[0], old)
        profile = dict(line.split("=", 1) for line in (root / "profile").read_text().splitlines())
        if (digest(old / "linux") != KERNEL_SHA or profile["new_uuid"] != fields[3] or
                profile["token"] != fields[2] or profile["lab"] != "0" or (root / "capacity").exists() or
                not (root / "reclaimed").is_file() or not (root / "migrate").is_file()):
            raise ValueError("Unrecognized pairing")
        shutil.copyfile(HERE / "internal-init", root / "init")
        shutil.copyfile(HERE / "internal-shutdown", root / "shutdown")
        # Refresh the runtime verifier as well as the early boot scripts.
        # The old kit's offline copy measurement stays paired with its runtime.
        (root / "check.pyz").unlink()
        observer(root / "check.pyz")
        capacity(root, initrd)
        seal(root, old, base, out / FILES[0], (old / "cmdline").read_text())
        menu = (source / FILES[1]).read_bytes()
        if menu.count(fields[4].encode()) != 1:
            raise ValueError("Unknown loader record")
        (out / FILES[1]).write_bytes(menu.replace(fields[4].encode(), digest(out / FILES[0]).encode()))
        shutil.copyfile(source / FILES[2], out / FILES[2])
        (out / "pair.txt").write_text("\n".join(fields[:4]+[digest(out / name) for name in FILES])+"\n")
        (out / "capacity.txt").write_text("shared-v1\n"+"\n".join(fields[4:6])+"\n")
        if previous is not None:
            prior = (previous / "pair.txt").read_text().splitlines()
            if (prior[:4] != fields[:4] or prior[4:] != [digest(previous / n) for n in FILES]
                    or (previous / "capacity.txt").read_bytes() != (out / "capacity.txt").read_bytes()
                    or (previous / FILES[1]).read_bytes() != menu.replace(fields[4].encode(), prior[4].encode())):
                raise ValueError("unrecognized shared-capacity predecessor")
            if previous_name not in ("mint-cap.efi", "mint-v18.efi"):
                raise ValueError("unknown previous boot filename")
            (out / "refresh.txt").write_text("\n".join(prior[4:6]+[previous_name])+"\n")


def geometry(table):
    parts = table["partitions"]
    if table["label"] != "gpt" or table["sectorsize"] != 512 or len(parts) != 7:
        raise ValueError("expected the paired seven-partition GPT")
    fields = [str(uuid.UUID(table["id"]))]
    for part in parts:
        fields.extend([str(uuid.UUID(part["uuid"])), str(uuid.UUID(part["type"])),
                       str(part["start"] * 512), str(part["size"] * 512)])
    return hashlib.sha256(":".join(fields).encode("ascii")).hexdigest()


def reclaimed_geometry(table, *, lab=False):
    # Match the final disk by offset. Windows can renumber GPT entries and
    # creates a new GUID for the replacement Windows Recovery partition.
    parts = [dict(p) for p in table["partitions"]]
    win, recovery, mint = parts[2:5]
    if (win["start"] + win["size"] != recovery["start"] or
            recovery["start"] + recovery["size"] != mint["start"]):
        raise ValueError("unrecognized Windows/WinRE/Mint boundaries")
    # The same boundary is calculated in Get-ReclaimProfile. Keep the gap
    # before any vendor partitions outside the space we are allowed to use.
    length = max(recovery["size"], (32 if lab else 2048) * 2048)
    if length >= mint["size"]:
        raise ValueError("no room for replacement recovery")
    recovery["size"] = length
    recovery["start"] = mint["start"] + mint["size"] - length
    win["size"] = recovery["start"] - win["start"]
    recovery["uuid"] = "replacement"
    del parts[4]
    lines = [table["id"].lower()]
    for part in parts:
        lines.append(" ".join(str(part[k]).lower() for k in ("start", "size", "uuid", "type")))
    return hashlib.sha256(("\n".join(lines) + "\n").encode("ascii")).hexdigest()


def package(seed, table, out, *, fixture=None, reuse=None, initrd=None):
    """The firmware binaries in seed are trusted inputs. Never run this on downloaded media."""
    out.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        old = base / "old"
        root = extract(seed / FILES[0], old)
        profile = dict(line.split("=", 1) for line in (root / "profile").read_text().splitlines())
        if (digest(old / "linux") != KERNEL_SHA or profile["release"] != RELEASE or
                profile["lab"] != "0" or profile["reuse_only"] != "1" or
                not all(re.fullmatch("[a-f0-9]{64}", profile[k]) for k in ("layout", "pair"))):
            raise ValueError("unsupported base UKI")
        cmd = (old / "cmdline").read_text()
        if fixture is not None:
            profile.update(lab="1", pair=fixture["pair_sha256"], layout=fixture["layout"])
            cmd += " console=ttyS0,115200 loglevel=5"
        if reuse is not None:
            previous = (reuse / "pair.txt").read_text().splitlines()
            if (fixture or len(previous) != 7 or previous[0] not in ("paired-v1", "paired-v2")
                    or previous[1] != geometry(table) or not re.fullmatch("[0-9a-f]{64}", previous[2])
                    or str(uuid.UUID(previous[3])) != previous[3]
                    or previous[4:] != [digest(reuse / name) for name in FILES]):
                raise ValueError("previous installation does not match this geometry")
            token, identity = previous[2:4]
            prior = extract(reuse / FILES[0], base / "prior")
            saved = dict(line.split("=", 1) for line in (prior / "profile").read_text().splitlines())
            if (saved["token"] != token or saved["new_uuid"] != identity or saved["lab"] != "0"
                    or saved["layout"] != profile["layout"] or saved["pair"] != profile["pair"]):
                raise ValueError("previous boot profile does not match the seed")
        else:
            identity = str(uuid.uuid4())
            token = secrets.token_hex(32)
        profile.update(token=token, new_uuid=identity, final_layout=reclaimed_geometry(table, lab=bool(fixture)),
                       image_uuid_hash=hashlib.sha256((identity + "\n").encode()).hexdigest())
        (root / "profile").write_text("".join(f"{k}={v}\n" for k, v in profile.items()))
        for name, target in (("internal-init", "init"), ("internal-shutdown", "shutdown"),
                             ("migrate-init", "migrate"), ("reclaimed-init", "reclaimed")):
            shutil.copyfile(HERE / name, root / target)
            (root / target).chmod(0o755)
        if not fixture:
            shutil.copyfile(HERE / "gu604vi/90-unsplit-gpu-wait.conf", root / "gpu-wait.conf")
        folder = root / "verify"
        if not (fixture and folder.exists()):
            folder.mkdir()
            observer(folder / "check.pyz")
            runtime(folder)
        shutil.copyfile(folder / "check.pyz", root / "check.pyz")
        efi = out / FILES[0]
        capacity(root, initrd)
        seal(root, old, base, efi, cmd)
        # The standalone unsigned GRUB has one fixed-width sha256sum record in its memdisk.
        menu = (seed / FILES[1]).read_bytes()
        previous = digest(seed / FILES[0]).encode("ascii")
        if (menu.count(previous) != 1 or FILES[0].encode("ascii") not in menu or
                (fixture is None and menu.count(table["partitions"][0]["uuid"].lower().encode("ascii")) != 1)):
            raise ValueError("wrong menu or UKI")
        (out / FILES[1]).write_bytes(menu.replace(previous, digest(efi).encode("ascii")))
        shutil.copyfile(seed / FILES[2], out / FILES[2])
        mode = "fixture" if fixture else "paired-v2"
        (out / "pair.txt").write_text("\n".join([mode, geometry(table), token, identity] +
                                                  [digest(out / name) for name in FILES]) + "\n")
        (out / "capacity.txt").write_text("shared-v1\n")
        return token


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path, help="trusted trial 11M directory containing EFI/Unsplit")
    parser.add_argument("geometry", type=Path, help="matching private sfdisk JSON")
    parser.add_argument("--mint-initrd", type=Path, help="trusted Mint initrd paired to this kernel")
    parser.add_argument("output", type=Path)
    parser.add_argument("--reuse-pair", type=Path, help="verified previous private kit for this same installation")
    args = parser.parse_args()
    seed = args.seed / "EFI/Unsplit"
    sums = dict(line.split()[::-1] for line in (args.seed / "SHA256SUMS").read_text().splitlines())
    for name in FILES:
        if digest(seed / name) != sums["EFI/Unsplit/" + name]:
            parser.error("seed digest mismatch")
    package(seed, json.loads(args.geometry.read_text())["partitiontable"], args.output, reuse=args.reuse_pair, initrd=args.mint_initrd)
