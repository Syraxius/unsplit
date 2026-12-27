"""One disposable Windows 11 disk, Mint migration and Ubuntu Desktop under BitLocker."""
import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

from research.bitlocker import lab
from research.bitlocker.lab import require, run
from research.desktop.desktop import ISO as UBUNTU, KERNELS

MINT = "a081ab202cfda17f6924128dbd2de8b63518ac0531bcfe3f1a1b88097c459bd4"
DBX = "3e56c3d9e5b12edbd9e4006413d87fba099de1eba33d2bea566e742166cb366a"
IMAGES = {"xa": ("xa", "main", "Mint Cinnamon"),
          "xb": ("xb", "fallback", "Ubuntu GNOME"),
          "upgrade": ("xa", "fallback", "Mint alternate kernel"),
          "other": ("xa", "main", "Policy refusal control")}
BOOT = "menu.raw"


def check_iso(path, expected):
    require(path.is_file(), "expected a regular ISO")
    with path.open("rb") as image:
        require(hashlib.file_digest(image, "sha256").hexdigest() == expected,
                "unexpected desktop ISO")


def mint_source(mint):
    check_iso(mint, MINT)
    run("7z", "e", mint, "casper/filesystem.squashfs")
    Path("filesystem.squashfs").rename("mint.squashfs")
    run("tar", "-cf", "modules.raw", "-C", "/", *["usr/lib/modules/" + k for k in KERNELS.values()])


def sources(args):
    mint_source(args.mint)
    check_iso(args.ubuntu, UBUNTU)
    run("7z", "e", args.ubuntu, "casper/minimal.squashfs", "casper/minimal.standard.squashfs")


def prepare_revocations():
    """Include the desktops' pending dbx update in the new virtual firmware before sealing."""
    from virt.firmware.varstore import autodetect

    update = "usr/share/secureboot/updates/dbx/dbxupdate_x64.bin"
    for name in ("mint.squashfs", "minimal.squashfs"):
        payload = subprocess.check_output(["unsquashfs", "-cat", name, update])
        require(hashlib.sha256(payload).hexdigest() == DBX, "unexpected desktop dbx update")
    Path("dbx.auth").write_bytes(payload)
    run("virt-fw-vars", "-i", "vars.fd", "--set-dbx", "dbx.auth", "-o", "update.fd")
    original = autodetect.open_varstore("vars.fd")
    entries = original.get_varlist()
    additions = autodetect.open_varstore("update.fd").get_varlist()["dbx"]
    base = entries["dbx"]
    require(len(base.data) == 76 and len(additions.data) == 17836,
            "unexpected OVMF revocation list, requalify the fixture")
    # Preserve all template entries and their timestamp. Never write the host store.
    expected = base.data + additions.data
    base.data = expected
    original.write_varstore("prepared.fd", entries)
    check = autodetect.open_varstore("prepared.fd").get_varlist()
    require(check["dbx"].data == expected and all(check[k].data == v.data
            for k, v in entries.items()), "unexpected firmware change")
    Path("prepared.fd").replace("vars.fd")
    print("PASS virtual dbx prepared before Windows and TPM enrollment")


def menu(args):
    prepare_revocations()
    run("sbsign", "--key", "lab.key", "--cert", "lab.pem", "--output", "boot.efi",
        lab.USR / "lib/systemd/boot/efi/systemd-bootx64.efi")
    run("mkfs.fat", "-F32", "-n", "USBRIDGE", "-C", BOOT, "262144")
    run("mmd", "-i", BOOT, "::/EFI", "::/EFI/BOOT", "::/EFI/Unsplit", "::/loader",
        "::/loader/entries")
    run("mcopy", "-i", BOOT, "boot.efi", "::/EFI/BOOT/BOOTX64.EFI")
    for name in ("policy", "independent"):
        run("openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072",
            "-out", name + ".key")
        run("openssl", "pkey", "-in", name + ".key", "-pubout", "-out", name + ".pem")
    for image, (slot, kernel, title) in IMAGES.items():
        version = KERNELS[kernel]
        run("bash", lab.HERE / "uki.sh", slot, "/lib/modules/" + version,
            "/boot/vmlinuz-" + version, args.alpine,
            lab.USR / "lib/systemd/boot/efi/linuxx64.efi.stub", image,
            "independent" if image == "other" else "policy", "desktop")
        print("UKI", image, Path(image + ".efi").stat().st_size, "bytes")
        Path(image + ".conf").write_text(f"title {title}\nversion {version}\nefi /EFI/Unsplit/{image}.efi\n")
        run("mcopy", "-i", BOOT, image + ".efi", "::/EFI/Unsplit/")
        run("mcopy", "-i", BOOT, image + ".conf", "::/loader/entries/")
    for key in ("policy.key", "independent.key"):
        Path(key).unlink()


def start(stage, image="xa", *, media=(), enroll=False):
    require(image in IMAGES, "unknown menu entry")
    Path("loader.conf").write_text(f"default {image}.conf\ntimeout 2\neditor no\nauto-entries yes\n")
    run("mcopy", "-o", "-i", BOOT, "loader.conf", "::/loader/")
    return lab.boot(stage, BOOT, linux_token="key.raw" if enroll else None,
                    direct_linux=not enroll, sources=media)


def seed():
    with Path("source.raw").open("xb") as out:
        out.truncate(24 * 1024**3)
    result = start("seed", media=("source.raw", "mint.squashfs", "modules.raw"))
    require("PASS prepared separate Mint ext4 source" in result.splitlines() and
            "Opening lab volume" not in result and "FAIL" not in result, "fixture preparation failed")
    print("PASS separate Mint source")


def enroll():
    lab.check_policy(start("seal", enroll=True), "seal")
    Path("key.raw").unlink()
    lab.check_policy(start("refuse", "other"), "refuse")
    print("PASS enrollment, external key disconnected, unauthorized policy refused")


def install(slot):
    media = ("source.raw",) if slot == "xa" else ("minimal.squashfs", "minimal.standard.squashfs", "modules.raw")
    result = start("deploy-" + slot, slot, media=media)
    lab.check_policy(result, "open", slot)
    require("PASS installed " + slot in result.splitlines() and
            "PASS packed image byte comparison" in result.splitlines() and
            "PASS authorized BitLocker open" in result.splitlines(), "installation incomplete")
    if slot == "xa":
        require("PASS offline Mint copy and checksum comparison" in result.splitlines(),
                "missing copy verification")
    print("PASS", "offline Mint import and file checks" if slot == "xa" else "Ubuntu GNOME deployment")


def check_session(log, image, previous):
    require(image in ("xa", "xb", "upgrade"), "invalid desktop selection")
    slot, kernel, _ = IMAGES[image]
    lab.check_policy(log, "open", slot)
    desktop = "cinnamon" if slot == "xa" else "gnome-shell"
    session = "changed" if previous else "same"
    found = re.findall(rf"^PASS {desktop} \+ Calculator ext4 ([0-9a-f]{{64}})$", log, re.M)
    require(len(found) == log.count(" + Calculator ext4 ") == 1 and
            (not previous or found[0] == previous), "unexpected desktop data")
    budget = re.findall(r"^GUARD ntfs=(\d+) ext4=(\d+) emergency=65536 old=\d+ target=\d+$", log, re.M)
    require(len(budget) == 1, "missing handoff budget")
    outer, inner = map(int, budget[0])
    margin = 262144
    require(65536 <= inner <= outer - margin + 8192, "unsafe budget")
    lines = log.splitlines()
    markers = ["PASS Linux Secure Boot", "START slot=" + slot, "Opening lab volume",
               "PASS authorized BitLocker open", "OBSERVE " + KERNELS[kernel],
               "PASS scratch 32 MiB session=" + session,
               f"PASS {desktop} + Calculator ext4 " + found[0], "PASS desktop checked encrypted shutdown"]
    require(all(log.count(prefix) == 1 for prefix in
                ("START slot=", "OBSERVE ", "PASS scratch ", "GUARD "))
            and all(lines.count(marker) == 1 for marker in markers)
            and sorted(markers, key=lines.index) == markers
            and log.count("Pass 5:") == 2 and "/dev/loop0 / ext4 rw," in log
            and log.index(markers[3]) < log.index("Pass 5:") < log.index("GUARD ")
            < log.index("OBSERVE ") < log.index("/dev/loop0 / ext4 rw,")
            < log.index(markers[-2]) < log.rindex("Pass 5:") < log.index(markers[-1]),
            "desktop boot or shutdown unverified")
    print("PASS", image, desktop, KERNELS[kernel], found[0], "free KiB", outer, inner)
    return found[0]


def verify_windows(history):
    lab.token("return.raw")
    Path("CHECK.TAG").touch()
    run("mcopy", "-i", "return.raw", "CHECK.TAG", "::/")
    lab.boot("return", "return.raw")
    report = lab.receipt("return.raw", "result.log")
    lab.check_windows(report, history=history)
    require({"PASS Windows sparse images", "PASS Windows read-only CHKDSK"} <= set(report.splitlines()),
            "missing NTFS checks")
    print("PASS Windows Secure Boot, BitLocker, handoffs, sparse files and CHKDSK")


def remove():
    for index in range(2):
        token = f"undo{index}.raw"
        lab.token(token)
        tag = "REMOVE.TAG" if index == 0 else "ABSENT.TAG"
        Path(tag).touch()
        run("mcopy", "-i", token, tag, "::/")
        lab.boot("undo" + str(index), token)
        report = lab.receipt(token, "result.log")
        if index == 0:
            require({"PASS removal identities", "PASS removed sealed credential"} <= set(report.splitlines()),
                    "Windows removal checks incomplete")
        require({"PASS windows", "SecureBoot True", "PASS clean Windows fixture"} <=
                set(report.splitlines()) and "Protection On" in report and
                re.search(r"^\s*TPM\s*$", report, re.M) and
                "External Key" not in report and "Clear Key" not in report and
                "ERROR:" not in report, "Windows-only recovery unverified")
    print("PASS Windows-only lab boot after removal")


def verify():
    seen, history = {}, []
    for index, image in enumerate(("xa", "xb", "upgrade", "xb", "xa")):
        slot = IMAGES[image][0]
        history.append(slot)
        seen[slot] = check_session(start("desktop" + str(index), image), image, seen.get(slot))
        require(len(set(seen.values())) == len(seen), "duplicate root data")
    verify_windows(history)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("iso", "alpine", "mint", "ubuntu"):
        parser.add_argument(name, type=lambda value: Path(value).resolve(strict=True))
    args = parser.parse_args()
    require(os.geteuid() != 0 and os.access("/dev/kvm", os.R_OK | os.W_OK),
            "ordinary account with KVM required")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="unsplit-bridge-") as temp, contextlib.chdir(temp):
        sources(args)
        lab.prepare(args, builder=menu)
        lab.provision()
        seed()
        enroll()
        install("xa")
        install("xb")
        verify()


if __name__ == "__main__":
    main()
