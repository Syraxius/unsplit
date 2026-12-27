#!/usr/bin/env python3
"""Install or run Unsplit in a new, private QEMU image workspace."""
import argparse
import contextlib
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from checkpoints import Store, flush_dir
from fixture import require


def status(store, *, verify=False):
    state = store.current()
    slot = state["active"]
    if verify:
        store.verify(slot)
        print("PASS active disk, EFI backup, TPM and maintenance media")
    print(f"Revision {state['serial']}  profile={slot['mode']}  active={slot['id']}")
    if state["previous"]:
        print(f"Rollback available to {state['previous']['id']} ({state['previous']['mode']})")
    pending = len(store.garbage(state))
    if pending or os.path.lexists(store.root / "NEXT"):
        print(f"Uncommitted state detected ({pending} generations). Run recover.")


def install_prepared(store):
    """Run from a private temporary build directory on the workspace filesystem."""
    import native_lab as lab
    import managed_vm as vm

    lab.deploy()
    vm.windows(first=True)
    sentinel = vm.add_linux()
    recovery = store.root / "maintenance.raw"
    Path("maintenance/usb.raw").rename(recovery)
    # Full builds also contain the PE staging tree. The VM consumes a fresh
    # private stick per check, never the saved maintenance image itself.
    Path("maintenance").rename("maintenance-source")
    vm.maintenance(recovery)
    gen = store.new()
    for name in ("disk.raw", "tpm", "fallback.efi"):
        Path(name).rename(gen / name)
    store.commit(gen, "dual", sentinel)
    print("PASS installed both operating systems")


def install(store, args):
    import native_lab as lab
    with tempfile.TemporaryDirectory(dir=store.root, prefix="build-") as tmp, contextlib.chdir(tmp):
        lab.prepare(args, persistent=True)
        install_prepared(store)


def install_new(target, args):
    """Publish a complete workspace, without replacing an existing path."""
    target = target.absolute()
    require(not os.path.lexists(target), "installation target already exists")
    # Linux renameat2(RENAME_NOREPLACE) also rejects an empty directory or
    # symlink created by another process while the guests were running.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".unsplit-") as tmp:
        staging = Path(tmp) / "workspace"
        with Store(staging).locked(create=True) as store:
            install(store, args)
            status(store)
            flush_dir(staging)
            if rename(-100, os.fsencode(staging), -100, os.fsencode(target), 1):
                code = ctypes.get_errno()
                raise OSError(code, os.strerror(code), target)
            flush_dir(target.parent)
    print(f"PASS published {target}")


def clean_state(store):
    state = store.current()
    require(not store.garbage(state) and not os.path.lexists(store.root / "NEXT"),
            "uncommitted state found, run recover first")
    return state


def session(store, action, interactive=False):
    import managed_vm as vm
    state = clean_state(store)
    slot = state["active"]
    profile, sentinel = slot["mode"], slot["sentinel"]
    require(action == "windows" or profile == "dual", "Linux is detached")
    gen = store.fork(slot)
    with contextlib.chdir(gen):
        if action == "linux":
            vm.linux("shell" if interactive else "check", sentinel)
        elif action == "windows":
            vm.windows(interactive=interactive, first=profile == "windows")
        elif action == "remove-linux":
            vm.restore_loader()
            profile = "windows"
        else:
            raise ValueError("unknown session")
        vm.maintenance(store.root / "maintenance.raw", remove=action == "remove-linux")
        Path("maintenance/usb.raw").unlink()
        if action == "remove-linux":
            # Verify the restored Windows-only boot path before publishing it.
            # The previous dual-boot checkpoint remains available for rollback.
            Path("maintenance").rename("removal")
            vm.windows(first=True)
            vm.maintenance(store.root / "maintenance.raw")
            Path("maintenance/usb.raw").unlink()
    store.commit(gen, profile, sentinel, state)
    store.discard(store.current())
    print(f"PASS committed {action}")


def crash_test(store):
    """Crash only scratch generations. A fresh checked Linux boot follows the cuts."""
    import managed_vm as vm
    state = clean_state(store)
    slot = state["active"]
    require(slot["mode"] == "dual", "Linux is detached")
    for point in ("reserve", "write", "trim"):
        gen = store.fork(slot)
        with contextlib.chdir(gen):
            try:
                vm.linux("cut-" + point, slot["sentinel"], cut=point)
            except vm.PowerCut as cut:
                require(str(cut) == point, "wrong crash checkpoint")
            else:
                raise ValueError("fault was not injected")
        require(store.current() == state, "power cut changed selected boot disk")
        store.recover()
        print(f"PASS SIGKILL {point}, original checkpoint verified", flush=True)
    session(store, "linux")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name, description in [
        ("install", "create a fresh bootable Windows and Linux lab"),
        ("status", "list the selected and previous generation"),
        ("verify", "verify the active checkpoint without booting"),
        ("boot", "start a checked session on a working copy"),
        ("recover", "verify the committed checkpoint and discard interrupted changes"),
        ("rollback", "switch to the verified previous checkpoint"),
        ("remove-linux", "detach Linux inside a copy, retaining a rollback checkpoint"),
        ("crash-test", "kill three disposable guests and boot the original again"),
    ]:
        p = commands.add_parser(name, help=description)
        p.add_argument("workspace", type=Path)
        if name == "install":
            for source in ("iso", "sdk", "wdk", "alpine", "kernel", "modules"):
                p.add_argument(source, type=lambda value: Path(value).resolve(strict=True))
        elif name == "boot":
            p.add_argument("system", choices=("linux", "windows"))
            p.add_argument("--interactive", action="store_true", help="open a local GTK window")
    return parser.parse_args()


def main():
    args = arguments()
    action = args.action
    require(os.geteuid() != 0, "run as an ordinary user")
    if action in ("install", "boot", "remove-linux", "crash-test"):
        require(os.access("/dev/kvm", os.R_OK | os.W_OK), "this lab needs KVM access")
        import managed_vm  # Check VM dependencies before creating a workspace.
        for tool in ("qemu-system-x86_64", "swtpm", "mcopy", "mtype", "mdel", "mrd"):
            require(shutil.which(tool), f"missing {tool}")
    if action == "install":
        require(args.modules.is_dir() and all(path.is_file() for path in
                (args.iso, args.sdk, args.wdk, args.kernel, args.alpine)), "invalid installation input")
        install_new(args.workspace, args)
        return
    with Store(args.workspace).locked() as store:
        if action == "recover":
            store.recover()
        elif action == "rollback":
            clean_state(store)
            store.rollback()
        elif action == "boot":
            session(store, args.system, args.interactive)
        elif action == "remove-linux":
            session(store, action)
        elif action == "crash-test":
            crash_test(store)
        status(store, verify=action == "verify")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Unsplit stopped: {exc}")
