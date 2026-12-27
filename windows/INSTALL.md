# Install the Unsplit alpha in a VM

The installer creates a new local QEMU workspace with Windows 11 Enterprise LTSC Evaluation and Alpine Linux. It accepts a new directory as its destination. It cannot install onto an existing PC, physical drive or user-supplied disk image. Run it as an ordinary user. Keep all personal data outside this lab.

**A session is the unit of recovery.** Files saved in a running guest become part of a checkpoint only when the guest shuts down cleanly and passes verification. If the guest crashes, recovery discards the entire session, including writes that the guest had flushed to disk. Keep an independent backup of anything you need.

## Requirements

Use x86-64 Ubuntu 24.04, Python 3.12, KVM access, four virtual CPU cores and 6 GiB of guest RAM. The workspace needs a local filesystem supporting sparse files, `SEEK_DATA`, `SEEK_HOLE`, directory sync and atomic renames. Start with at least 65 GiB free for an empty lab. A fully populated 80 GiB guest can require space for three copies plus the recovery media. Leave additional host headroom. The space shown inside the guest does not include this host overhead.

The host tools come from the following Ubuntu packages.

```text
7zip busybox-static clang-18 cpio dmsetup dosfstools e2fsprogs
gcc-mingw-w64-x86-64-posix lld-18 mtools ntfs-3g openssl osslsigncode
ovmf python3-hivex qemu-system-x86 seabios swtpm systemd-boot-efi
wimtools zstd
```

Interactive sessions additionally need a local graphical desktop and QEMU's GTK backend from `qemu-system-gui`. All automated runs use the headless backend. The VM has no network, host directory share or physical storage passthrough. Secure Boot is off inside the VM. The test driver has a temporary local signature.

Supply the [three Microsoft inputs](README.md#reproduce) and the [Alpine minirootfs, kernel and modules](native/README.md#reproduce) yourself under their respective terms. Use the pinned x64 English Windows evaluation ISO. The host verifies the ISO, SDK, WDK and Alpine archive by SHA-256. Use a trusted, readable Ubuntu kernel and its matching modules. The tested kernel was 6.8.0-31-generic. Neither the Windows evaluation license nor any third-party software is distributed with this source release.

## First installation

Run from the repository root. Keep the workspace outside the repository. Choose a path that does not already exist.

```sh
machine="$HOME/unsplit-demo"
python3 -B windows/unsplit.py install "$machine" \
  /path/to/windows.iso /path/to/sdk.nupkg /path/to/wdk.nupkg \
  /path/to/alpine-minirootfs-3.22.8-x86_64.tar.gz \
  /path/to/vmlinuz-6.8.0-31-generic /path/to/lib/modules/6.8.0-31-generic
python3 -B windows/unsplit.py status "$machine"
python3 -B windows/unsplit.py verify "$machine"
```

The installer builds the test driver and private setup media, partitions a blank image through Windows PE, applies Windows with DISM and checks NTFS. It starts Windows in Audit Mode, backs up the EFI fallback loader and installs the Linux boot entry and ext4 root. It checks the Linux sentinel, runs e2fsck and checks NTFS again from PE. The completed directory appears only after a successful install. A concurrent creation of the destination aborts publication. A host crash during installation can leave an unpublished `.unsplit-*` directory beside the target. Treat that directory as incomplete and sensitive.

## Boot and recover

```sh
python3 -B windows/unsplit.py boot "$machine" linux
python3 -B windows/unsplit.py boot "$machine" windows
python3 -B windows/unsplit.py boot "$machine" linux --interactive
python3 -B windows/unsplit.py boot "$machine" windows --interactive
```

By default a boot performs an unattended check and shuts down. The interactive Linux session offers a minimal Alpine root shell. Type `exit` to start checked shutdown. In Windows stay in Audit Mode and shut down from the Start menu. Closing QEMU's window invalidates the session. A Linux session compares the sentinel with the checkpoint. Windows acknowledges a fresh boot token after checking Explorer and the disk driver. Windows PE runs read-only CHKDSK before publication. Wait for the command to finish.

| Command after `python3 -B windows/unsplit.py` | Effect |
| --- | --- |
| `status "$machine"` | Read the selection record and list outstanding work. |
| `verify "$machine"` | Hash the selected disk, EFI backup, TPM files and maintenance image without booting. |
| `recover "$machine"` | Verify the selected checkpoint and discard interrupted work. All uncommitted changes are lost. |
| `rollback "$machine"` | Verify the previous checkpoint and exchange the two generations. Subsequent sessions start from that saved state. |
| `crash-test "$machine"` | Kill three scratch guests during reservation replacement, data writing and after trimming. Verify the original after each kill, then start and commit one checked Linux boot. |
| `remove-linux "$machine"` | Remove the sparse image and rescue file in a working copy, restore the saved EFI fallback loader, check NTFS and test a Windows-only boot. |

The last successful operation retains **one** previous checkpoint. To undo Linux removal, run `rollback` before another successful session replaces the previous checkpoint. Removing Linux preserves the lab's Windows files, shifted GPT layout, test driver and Audit Mode startup checks. It does not convert the image into an ordinary physical Windows installation. To retire the entire VM, remove only its private workspace after all sessions stop and you have saved anything needed elsewhere.

## What survives a crash

[The checkpoint store](checkpoints.py) takes an exclusive advisory lock, checks the current files and clones them into a new generation. It requests a filesystem reflink and otherwise copies sparse data. Each new session uses a private TPM and firmware variable file. The host syncs the completed state and replaces a checksummed `CURRENT` file atomically. Recovery follows that pointer, never the newest directory name. A failed checksum stops automatic recovery. If the active image is damaged and a previous checkpoint is available, use `rollback`. If the selection record itself is damaged, preserve the workspace for inspection.

This design is intended for a trusted local user. The digests detect accidental changes. Someone who can rewrite the images and the selection record can forge the evidence. The [Lean model](native/Checkpoint.lean) proves that a valid starting selection stays valid over a sequence of checked publications, rollbacks and interruptions, provided the working files are isolated and publication is atomic. It does not prove that the host filesystem, QEMU or either driver implements those assumptions.

The host performs substantial reads and may copy the entire allocated disk before each boot. This alpha establishes a recovery boundary for the VM. Production use needs durable recovery inside the storage layer, physical power-loss testing, driver signing and performance measurements.
