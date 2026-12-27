"""Transactions on the disposable, networkless bridge VM only."""
import contextlib
import os
from pathlib import Path
import shutil

from manager.plan import GIB, require
from manager.store import Store, BASE
from research.bitlocker import lab
from research.bridge import runner
from windows.checkpoints import regular


def report(record):
    return {"generation": record["id"], "status": record["mode"],
            "checked_sessions": len(record["history"]), "previous": record["previous"],
            "physical_installation": False}


def keep_vm(folder):
    # Only called on a new copy after its QEMU and TPM processes exited.
    for name in BASE:
        regular(folder / name)
    for child in folder.iterdir():
        if child.name == "tpm" or child.name in BASE:
            continue
        if child.is_symlink():
            raise ValueError("unexpected link in new generation")
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def session(image, history, samples):
    slot = runner.IMAGES[image][0]
    data = runner.check_session(runner.start("session" + str(len(history)), image),
                                image, samples.get(slot))
    samples[slot] = data
    require(len(set(samples.values())) == len(samples), "duplicated identity")
    history.append(slot)


def transaction(args):
    create = args.action == "install"
    store = Store(args.lab)
    if create:
        for key in ("iso", "alpine", "mint", "ubuntu"):
            path = getattr(args, key).resolve(strict=True)
            require(path.is_file(), "regular lab media required")
            setattr(args, key, path)
    if args.action == "migrate":
        args.mint = args.mint.resolve(strict=True)
    with store.locked(create=create) as db:
        if args.action == "recover":
            return report(db.recover(rollback=args.rollback))
        prior = None if create else db.current()
        if args.action == "status":
            return report(prior)
        require(os.access("/dev/kvm", os.R_OK | os.W_OK), "lab requires KVM")
        mode = "ubuntu" if create else prior["mode"]
        history = [] if create else prior["history"].copy()
        samples = {} if create else prior["samples"].copy()
        if args.action == "migrate":
            require(mode == "ubuntu", "the fixture already contains Mint or was removed")
        if args.action == "uninstall":
            require(mode == "dual" and args.confirm == prior["id"],
                    "specify the verified dual generation with --confirm")
        budget = 52 * GIB if create else sum((db.folder(prior["id"]) / f).stat().st_blocks
                                            for f in BASE) * 512 + (30 if args.action == "migrate" else 6) * GIB
        require(shutil.disk_usage(db.root).free >= budget,
                f"insufficient space for an independent VM transaction, need {budget} bytes free")
        folder = db.new(prior)
        with contextlib.chdir(folder):
            if create:
                Path("tpm").rmdir()
                runner.sources(args)
                lab.prepare(args, builder=runner.menu)
                lab.provision()
                for item in ("install.wim", "setup.raw", "install.swm", "install2.swm", "mint.squashfs"):
                    Path(item).unlink(missing_ok=True)
                shutil.rmtree("media")
                runner.enroll()
                runner.install("xb")
                session("xb", history, samples)
                lab.token("return.raw")
                Path("ONE.TAG").touch()
                lab.run("mcopy", "-i", "return.raw", "ONE.TAG", "::/")
                lab.boot("return", "return.raw")
                receipt = lab.receipt("return.raw", "result.log")
                lab.check_windows(receipt, history=history)
                require("PASS Windows Ubuntu sparse image" in receipt.splitlines(),
                        "Windows did not open the Ubuntu image")
                print("PASS Windows Ubuntu sparse image")
            elif args.action in ("migrate", "verify"):
                if args.action == "migrate":
                    runner.mint_source(args.mint)
                    runner.seed()
                    runner.install("xa")
                    mode = "dual"
                require(mode == "dual", "migrate the Mint fixture before full verification")
                for image in ("xa", "xb", "upgrade", "xb", "xa"):
                    session(image, history, samples)
                runner.verify_windows(history)
            elif args.action == "uninstall":
                # The entire original encrypted VM and its matching TPM are retained as export.
                runner.remove()
                mode = "windows"
            else:
                raise ValueError("unknown transaction")
            keep_vm(folder)
        db.publish(folder, mode, prior, history=history, samples=samples)
        return report(db.current())
