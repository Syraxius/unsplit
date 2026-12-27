"""Disposable Secure Boot and BitLocker interop experiment. No host disk arguments."""

import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
ISO = "67cec5865eaa037a72ddc633a717a10a2bed50778862267223ddb9c60ef5da68"
ALPINE = "2d7f46af9b7e86ad64ebeba3fe9b75b62dd5b259e708afb2ab21268f627696e5"
USR = Path(os.environ.get("FIRMWARE_USR", "/usr"))
OVMF = USR / "share/OVMF"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args, script=None):
    subprocess.run(args, check=True, input=script, text=True, stdout=subprocess.DEVNULL)


def receipt(image, name):
    # Windows output stays in the disposable lab. Never print protector material.
    return subprocess.check_output(["mtype", "-i", image, "::/" + name],
                                   text=True, errors="replace")


def prepare(args, *, builder=None):
    for path, expected in [(args.iso, ISO), (args.alpine, ALPINE)]:
        require(path.is_file(), "regular file required")
        with path.open("rb") as source:
            require(hashlib.file_digest(source, "sha256").hexdigest() == expected,
                    f"unexpected input: {path.name}")
    # Enroll a throwaway signing certificate in this VM's variable store only.
    run("openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-days", "3",
        "-keyout", "lab.key", "-out", "lab.pem", "-subj", "/CN=Unsplit disposable lab/")
    run("virt-fw-vars", "-i", OVMF / "OVMF_VARS_4M.ms.fd", "--add-db",
        "65ad5d86-75f4-4997-9dfc-8a50b946634d", "lab.pem", "--sb", "-o", "vars.fd")
    (builder or build_linux)(args)
    Path("lab.key").unlink()
    run("7z", "x", "-omedia", args.iso, "efi/*", "boot/*", "bootmgr*",
        "sources/boot.wim", "sources/install.wim")
    media = Path("media")
    (media / "sources/install.wim").rename("install.wim")
    run("wimsplit", "install.wim", "install.swm", "3200")
    (media / "OPTDPE.TAG").touch()
    shutil.copyfile(HERE.parents[1] / "windows/native/audit.xml", media / "audit.xml")
    for name in ("setup.cmd", "probe.cmd"):
        (media / name).write_text((HERE / name).read_text(), newline="\r\n")
    Path("winpeshl.ini").write_text(
        "[LaunchApps]\n%SYSTEMROOT%\\System32\\cmd.exe, /c X:\\Windows\\System32\\setup-lab.cmd\n",
        newline="\r\n")
    run("wimupdate", media / "sources/boot.wim", "2",
        script="add winpeshl.ini /Windows/System32/winpeshl.ini\n"
               "add media/setup.cmd /Windows/System32/setup-lab.cmd\n")
    run("mkfs.fat", "-F32", "-n", "OPINSTALL", "-C", "setup.raw", str(6 * 1024**2))
    run("mcopy", "-i", "setup.raw", "-s", *sorted(media.iterdir()),
        *sorted(Path(".").glob("install*.swm")), "::/")


def build_linux(args):
    def image(name, slot, kernel, modules, signer="policy"):
        run("bash", HERE / "uki.sh", slot, modules, kernel, args.alpine,
            USR / "lib/systemd/boot/efi/linuxx64.efi.stub", name, signer if args.tpm else "",
            "shared" if args.shared else "small")

    # Firmware signing and permission to unlock are deliberately independent.
    authorities = ("policy", "independent") if args.tpm else ()
    for name in authorities:
        run("openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072",
            "-out", name + ".key")
        run("openssl", "pkey", "-in", name + ".key", "-pubout", "-out", name + ".pem")
    image("xa", "xa", args.kernel_a, args.modules_a)
    image("xb", "xb", args.kernel_b, args.modules_b)
    if args.tpm:
        image("upgrade", "xa", args.kernel_b, args.modules_b)
        image("other", "xa", args.kernel_a, args.modules_a, "independent")
    for name in authorities:
        Path(name + ".key").unlink()


def token(name, enroll=False):
    run("mkfs.fat", "-F32", "-n", "OPTDAUX", "-C", name, "65536")
    for tag in (["OPTD.TAG", "NEW.TAG"] if enroll else ["OPTD.TAG"]):
        Path(tag).touch()
        run("mcopy", "-i", name, tag, "::/")


def boot(stage, stick, *, linux_token=None, direct_linux=False, sources=(), home=False, data=False,
         oobe=False, recovery=None):
    # Only fixed filenames in a new 0700 temporary directory are used by QEMU.
    # A blank log stick replaces the key on Windows verification boots.
    require(not (direct_linux and linux_token is not None), "unexpected key drive")
    require(not sources or direct_linux, "unexpected installation media")
    require(not oobe or (stage=="oobe" and home and not data and not direct_linux and
                        linux_token is None and not Path("monitor").exists() and
                        not Path.cwd().stat().st_mode & 0o077), "expected private Home setup")
    require(not data or (home and not direct_linux and not linux_token and stage != "setup"),
            "unexpected Home data disk")
    if recovery:
        require(home and stage.startswith('system-') and not data and not oobe and not direct_linux
                and not linux_token and Path("disk.raw").stat().st_size==68<<30 and
                not Path.cwd().stat().st_mode & 0o077 and not Path('keys').exists(),
                "expected disposable Enterprise snapshot")
    for name in ("vars.fd", "disk.raw", stick, *([linux_token] if linux_token else []),
                 *(["data.raw"] if data else [])):
        p = Path(name)
        require(p.parent == Path(".") and p.is_file() and not p.is_symlink() and
                p.stat().st_nlink == 1, "unsafe fixture")
    usb_first = direct_linux or linux_token is not None or stage == "setup"
    cmd = [
        "qemu-system-x86_64", "-nodefaults", "-machine", "q35,accel=kvm,smm=on",
        "-global", "driver=cfi.pflash01,property=secure,value=on",
        "-cpu", "EPYC-Milan-v2" if home else "host", "-smp", "4,sockets=1,cores=4,threads=1", "-m", "6144",
        "-display", "none", "-nic", "none", "-monitor", "unix:monitor,server=on,wait=off" if oobe else "none",
        "-device", f"VGA,romfile={USR}/share/seabios/vgabios-stdvga.bin",
        "-serial", f"file:{stage}.txt",
        "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.secboot.fd",
        "-drive", "if=pflash,unit=1,format=raw,file=vars.fd",
        "-chardev", "socket,id=ctpm,path=tpm.sock", "-tpmdev", "emulator,id=tp,chardev=ctpm",
        "-device", "tpm-tis,tpmdev=tp", "-device", "qemu-xhci", "-device", "usb-kbd",
        "-drive", "if=none,id=ssd,format=raw,file=disk.raw",
        "-device", "ide-hd,drive=ssd,bus=ide.0,model=UNSPLIT-AUTH-LAB,serial=OPT-D-TEST"  # gitleaks:allow synthetic disk model
                   + ("" if usb_first or (stage.startswith("system-") and stage!="system-create") else ",bootindex=1"),
        "-drive", f"if=none,id=usb,format=raw,file={stick}",
        "-device", "usb-storage,drive=usb,removable=on" + (",bootindex=1" if usb_first else ""),
    ]
    if recovery:
        # A fresh TPM prompts Windows for recovery. The original TPM, NVRAM and
        # system drive never receive writes from this rehearsal.
        for i,arg in enumerate(cmd):
            if arg.endswith('file=disk.raw') or arg.endswith('file=vars.fd'):
                cmd[i]=arg+',snapshot=on'
        cmd+=['-qmp','unix:keys,server=on,wait=off']
    if oobe:
        # Present no setup media or USB controls to the stock Home setup.
        del cmd[-4:]
    if data:
        require(Path("data.raw").stat().st_size == 25 << 30, "wrong virtual USB size")
        cmd += ["-drive", "if=none,id=data,format=raw,file=data.raw",
                "-device", "usb-storage,drive=data,removable=on,serial=UNSPLIT-TEST"]
    if direct_linux or linux_token:
        cmd += ["-no-reboot"]
    for index, name in enumerate(sources):
        path = Path(name)
        require(name in ("mint.squashfs", "minimal.squashfs", "minimal.standard.squashfs",
                         "modules.raw", "source.raw") and path.is_file()
                and not path.is_symlink() and path.stat().st_nlink == 1, "unsafe input")
        seed = name == "source.raw" and stage == "seed" and index == 0
        cmd += ["-drive", f"if=none,id=src{index},file={name},format=raw"
                + ("" if seed else ",readonly=on"),
                "-device", f"virtio-blk-pci,drive=src{index},serial=BRIDGE{index}"]
    if linux_token:
        cmd += ["-drive",
                f"if=none,id=token,file={linux_token},format=raw,snapshot=on",
                "-device", "ide-hd,bus=ide.1,drive=token,model=LABTOKEN"]
    print(f"Starting {stage}", flush=True)
    state='tpm'
    if recovery:
        state='new-tpm-'+stage
        Path(state).mkdir(mode=0o700)
    with subprocess.Popen(["swtpm", "socket", "--tpm2", "--tpmstate", "dir="+state,
                           "--ctrl", "type=unixio,path=tpm.sock", "--terminate"]) as tpm:
        try:
            for _ in range(120):
                if Path("tpm.sock").is_socket() or tpm.poll() is not None:
                    break
                time.sleep(.04)
            require(tpm.poll() is None and Path("tpm.sock").is_socket(), "no virtual TPM")
            if recovery:
                with subprocess.Popen(cmd) as guest:
                    try:
                        recovery(guest)
                        require(guest.wait(timeout=300)==0,'Windows recovery guest failed')
                    finally:
                        if guest.poll() is None: guest.kill()
                        Path('keys').unlink(missing_ok=True)
            else:
                subprocess.run(cmd, check=True, timeout=900)
        finally:
            if tpm.poll() is None:
                tpm.terminate()
            tpm.wait(timeout=10)
            Path("tpm.sock").unlink(missing_ok=True)
    return Path(stage + ".txt").read_text(errors="replace")


def check_windows(report, *, history=()):
    lines = [line.strip() for line in report.splitlines()]
    require("SecureBoot True" in lines and "PASS windows" in lines, "Windows boot unverified")
    marker, status = report.rpartition("Conversion Status:")[1:]
    require(marker and status.strip().startswith(("Used Space Only Encrypted", "Fully Encrypted")),
            "conversion incomplete")
    for pattern in (r"Percentage Encrypted:\s+100\.0%", r"Protection Status:\s+Protection On",
                    r"Encryption Method:\s+XTS-AES", r"^\s*TPM\s*$", r"^\s*External Key\s*$"):
        require(re.search(pattern, status, re.M), f"missing BitLocker evidence: {pattern}")
    require("Clear Key" not in status and "ERROR:" not in report, "unexpected Windows status")
    require([x for x in lines if x.startswith("Linux checked ")] ==
            [f"Linux checked {slot}" for slot in history], "wrong Linux handoff history")


def check_linux(report, slot, *, deny=False, expected=None):
    lines = report.splitlines()
    require(slot in ("xa", "xb"), "unknown installation")
    require("PASS Linux Secure Boot" in lines and f"START slot={slot}" in lines
            and "FAIL" not in report, "missing signed Linux boot")
    refusal = "REFUSE no external key, Windows volume not opened"
    if deny:
        require(refusal in lines and "Opening lab volume" not in report
                and "PASS authorized BitLocker open" not in lines
                and "PASS root=" not in report and "/dev/dm-" not in report,
                "no-key boot did not stop")
        return
    require(refusal not in lines and "PASS authorized BitLocker open" in lines and
            "PASS encrypted shutdown" in lines and report.count("Pass 5:") == 2 and
            "/dev/loop0 / ext4 rw," in report and "/dev/dm-0 /host ntfs3 rw," in report,
            "missing mount or shutdown check")
    root = re.findall(rf"^PASS root={slot} kernel=(\S+) Alpine=3\.22\.8$", report, re.M)
    files = re.findall(r"^([a-f0-9]{64})  /keep$", report, re.M)
    require(len(root) == len(files) == report.count("PASS root=") == 1,
            "wrong root or missing checksum")
    data = (root[0], files[0])
    if expected:
        require(expected == data and "/keep: OK" in lines, "root or contents changed")
    else:
        require("/keep: OK" not in lines, "root already existed at first boot")
    return data


def check_policy(report, mode, slot="xa"):
    lines = report.splitlines()
    absent = "PASS external key drive absent"
    sealed = "PASS TPM enrollment round trip"
    refused = "REFUSE no matching PCR signature, Windows volume not opened"
    unlocked = "PASS TPM credential released"
    closed = "PASS late credential release refused"
    require(mode in ("seal", "refuse", "open"), "invalid TPM test")
    require("FAIL" not in report and lines.count("PASS Linux Secure Boot") == 1 and
            lines.count(f"START slot={slot}") == 1, "invalid measured boot")
    for evidence, wanted in ((absent, mode != "seal"), (sealed, mode == "seal"),
                             (refused, mode == "refuse"), (unlocked, mode == "open"),
                             (closed, mode != "refuse")):
        require(lines.count(evidence) == int(wanted), "unexpected TPM evidence: " + evidence)
    if mode != "open":
        require("Opening lab volume" not in report and "PASS authorized BitLocker open" not in report
                and "PASS root=" not in report and "/dev/dm-" not in report,
                "unexpected access to BitLocker")
        return
    require(lines.count("Opening lab volume") == 1 and
            lines.index(absent) < lines.index(unlocked) < lines.index(closed) <
            lines.index("Opening lab volume"), "wrong credential release sequence")


def check_tpm(report, mode, slot="xa", expected=None):
    check_policy(report, mode, slot)
    if mode == "open":
        return check_linux(report, slot, expected=expected)


def check_space(report):
    budgets = re.findall(r"^BUDGET ntfs=(\d+) ext4=(\d+) margin=(\d+)$", report, re.M)
    samples = re.findall(r"^SPACE ntfs=(\d+),(\d+),(\d+) sectors=(\d+),(\d+),(\d+)$", report, re.M)
    require(len(samples) == len(budgets) == 1, "missing or duplicate capacity observations")
    outer, inner, margin = map(int, budgets[0])
    require(margin == 262144 and inner >= 65536 and abs(outer - inner - margin) <= 8192,
            "unexpected admission gap")
    before, written, after, base, allocated, end = map(int, samples[0])
    require(abs(outer - before) <= 8192 and 0 < written < before and written < after,
            "inconsistent NTFS samples")
    require(0 < base < allocated and 0 < end < allocated, "inconsistent allocation samples")
    # Stat reports 512-byte blocks. Allow 2 MiB of measurement variation.
    changes = (before - written, after - written, (allocated - base) // 2, (allocated - end) // 2)
    require(all(abs(change - 32768) <= 2048 for change in changes), "space was not returned")
    print("PASS shared KiB", *budgets[0], "NTFS", before, written, after,
          "sectors", base, allocated, end)


def measured_boots(*, shared=False):
    check_tpm(boot("seal", "xa.raw", linux_token="key.raw"), "seal")
    # The only plaintext startup-key drive is never attached on later boots.
    Path("key.raw").unlink()
    print("PASS enrollment, startup key drive removed")
    check_tpm(boot("refuse", "other.raw", direct_linux=True), "refuse")
    print("PASS Secure Boot accepted the independent image, unlock refused")
    seen = {}
    history = []
    for i, image in enumerate(("xa", "xb", "upgrade", "xb", "xa")):
        slot = "xa" if image == "upgrade" else image
        history.append(slot)
        expected = seen.get(slot)
        if image == "upgrade":
            # Same installation and data, now using B's kernel build.
            expected = (seen["xb"][0], seen["xa"][1])
        report = boot(f"auto{i}", image + ".raw", direct_linux=True)
        data = check_tpm(report, "open", slot, expected)
        if shared:
            check_space(report)
        seen.setdefault(slot, data)
        if i == 1:
            require(seen["xa"][0] != seen["xb"][0], "use two different kernel releases")
            require(seen["xa"][1] != seen["xb"][1], "roots share a sentinel")
        print("PASS", image, slot, *data)
    token("return.raw")
    if shared:
        Path("CHECK.TAG").touch()
        run("mcopy", "-i", "return.raw", "CHECK.TAG", "::/")
    boot("return", "return.raw")
    report = receipt("return.raw", "result.log")
    check_windows(report, history=history)
    if shared:
        require("PASS Windows sparse images" in report.splitlines() and
                "PASS Windows read-only CHKDSK" in report.splitlines(),
                "Windows did not validate both sparse images and NTFS")
        print("PASS Windows sparse images and read-only CHKDSK")
    print("PASS Windows saw all five handoffs without external key")


def provision():
    with open("disk.raw", "xb") as disk:
        disk.truncate(80 * 1024**3)
    Path("tpm").mkdir()
    boot("setup", "setup.raw")
    require("PASS deploy" in receipt("setup.raw", "pe.log").splitlines(), "deployment failed")
    token("key.raw", enroll=True)
    boot("enroll", "key.raw")
    report = receipt("key.raw", "result.log")
    if "The TPM does not have" in report and "an owner set" in report:
        # A cold restart gives Windows another chance to finish virtual TPM provisioning.
        require("Fully Decrypted" in report, "unexpected encryption state")
        run("mdel", "-i", "key.raw", "::/result.log")
        boot("retry", "key.raw")
        report = receipt("key.raw", "result.log")
    require("PASS startup key" in report.splitlines() and
            "PASS virtual TPM owned" in report.splitlines(), "enrollment failed")
    check_windows(report)
    token("plain.raw")
    boot("windows", "plain.raw")
    check_windows(receipt("plain.raw", "result.log"))
    print("PASS Windows without external key")


def experiment(*, tpm=False, shared=False):
    provision()
    if tpm:
        measured_boots(shared=shared)
        return
    check_linux(boot("deny", "xa.raw", linux_token="plain.raw"), "xa", deny=True)
    print("PASS Linux without external key refused")
    seen = {}
    history = ("xa", "xb", "xa", "xb")
    for i, slot in enumerate(history):
        report = boot(f"linux{i}", f"{slot}.raw", linux_token="key.raw")
        seen[slot] = check_linux(report, slot, expected=seen.get(slot))
        print("PASS", slot, *seen[slot])
    require(seen["xa"][1] != seen["xb"][1], "roots share a sentinel")
    require(seen["xa"][0] != seen["xb"][0], "use two different kernel releases")
    token("return.raw")
    boot("return", "return.raw")
    check_windows(receipt("return.raw", "result.log"), history=history)
    print("PASS Windows saw all four handoffs without external key")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tpm", action="store_true",
                        help="seal the lab startup credential to a signed Linux boot policy")
    parser.add_argument("--shared", action="store_true",
                        help="with --tpm, exercise 80 GiB sparse roots and NTFS reclamation")
    for name in ("iso", "alpine", "kernel_a", "modules_a", "kernel_b", "modules_b"):
        parser.add_argument(name, type=lambda path: Path(path).resolve(strict=True))
    args = parser.parse_args()
    if args.shared and not args.tpm:
        parser.error("--shared requires --tpm")
    require(os.geteuid() != 0 and os.access("/dev/kvm", os.R_OK | os.W_OK),
            "run as a regular user with KVM access")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="unsplit-enrollment-") as temp, contextlib.chdir(temp):
        prepare(args)
        experiment(tpm=args.tpm, shared=args.shared)


if __name__ == "__main__":
    main()
