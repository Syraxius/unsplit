# Dual boot and shared capacity

**Use disposable QEMU guests only.** [The runner](../native_lab.py) creates its own disk. It takes no destination device argument. Never reuse the startup scripts, filter or partitioning commands on a real machine.

## What ran

One 80 GiB logical disk, one EFI System Partition and one NTFS data partition survived four Windows desktop boots, three Linux boots and two Windows PE capacity tests. A Microsoft Reserved Partition occupies another 16 MiB. Each boot starts a fresh QEMU process with the same SATA image. The guest has no network, host filesystem share or physical storage passthrough.

| Stage | Check | Recorded outcome |
| --- | --- | --- |
| Prepare | Apply the split image with DISM and run read-only CHKDSK | Windows reported no filesystem problems. |
| W1 | Boot installed Windows 11, verify Explorer, driver, Disk 0 size and partition count | 80 GiB, three partitions. Create a 1 GiB recovery file and a 64 MiB test file. |
| L2 | Install Alpine 3.22.8 once and run its shell as PID 1 from ext4 | Wrote a 128 MiB payload and 1 MiB checksum sentinel. NTFS free space fell by 133,228 KiB. |
| W2 | Read the Linux marker and delete the Windows test file | Windows measured 144.41 MiB allocated to the sparse image. |
| L3 | Verify both hashes, delete the payload and discard its blocks | ext4 gained 75,440 KiB across the Windows boot. Deletion returned 131,028 KiB to NTFS. |
| W3 | Check the sparse allocation again | 17.30 MiB allocated. Windows saw 127.11 MiB returned. |
| Pressure | Use Windows PE with the installed OS offline to reserve almost all remaining space | 163,840 KiB available. An oversized NTFS allocation returned Windows error 112. |
| L4 | Write until ext4 returns ENOSPC | Started with 163,404 KiB. At zero, NTFS3 showed 46,092 KiB free. The sentinel survived. Cleanup restored 163,404 KiB on ext4. |
| Release | Reboot PE and remove the pressure file | 67.29 GiB available on NTFS. |
| W4 | Boot the installed desktop, read the final marker and check the driver | Explorer running, 67.26 GiB available. |
| Check volume | Check NTFS again from PE | Windows reported no filesystem problems after the full sequence. |

The [recorded reports](results.txt) omit firmware escape sequences, machine names, transfer speeds and unrelated service fields. [The verifier](verify.py) checks OS identity, markers, image allocation, capacity deltas, disk-full errors, checksums and recovery. [The regression tests](../test_native.py) replay the transcript and corrupt individual readings to exercise rejection paths.

### Why deployment uses DISM

An earlier run passed the boots, hashes and ext4 checks, then Windows [CHKDSK](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/chkdsk) reported incorrect information in file record 5. A separate fresh disk reproduced the error immediately after applying the full Windows image with host-side `wimapply`, before any Linux guest booted. That control is the `baseline` section of the transcript. It isolates the failure to the earlier deployment path. The exact source of the metadata difference is unknown.

The current runner uses wimlib only to prepare installation media and DISM inside the guest to populate NTFS. Both the [deployment](deploy.cmd) and [final check](check-volume.cmd) run read-only CHKDSK while the installed Windows OS is offline. A failed check stops the run. The runner never requests repair.

## How the handoff works

1. Windows PE partitions the blank disk through the [test-signed lower disk filter](../README.md). The host prepares [split installation media](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/split-a-windows-image--wim--file-to-span-across-multiple-dvds). Inside PE, [DISM deploys Windows](deploy.cmd) through the filter. PE checks NTFS and runs BCDBoot. The host installs a second static GPT in the guard areas so firmware can address the same partitions by physical LBA. The verifier compares those areas byte for byte after subsequent boots and checks both logical GPT copies and CRCs.
2. Windows boots into [Audit Mode](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/boot-windows-to-audit-mode-or-oobe). The startup script disables hibernation, runs the disk probe and records the [Windows reserved allocation units](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/ns-fileapi-disk_space_information). The deployed evaluation image was offline and displayed an expired license. These are short tests of an installed desktop. They skip interactive setup and account creation.
3. The runner adds [systemd-boot](https://www.freedesktop.org/software/systemd/man/258/loader.conf.html) to the test ESP. It selects Linux or Windows by setting the menu default before power-on. Both OS boots use the disk alone. Only the PE stages attach a temporary USB image. OVMF uses fresh variables each time and swtpm retains its state for the series.
4. [Linux early boot](init) checks the disk geometry, maps the same 32,768-sector offset with device-mapper and probes NTFS. It checks the handoff markers on a read-only mount before requesting write access. Linux uses [NTFS3](https://docs.kernel.org/filesystems/ntfs3.html) to open the sparse 80 GiB file at `C:\Unsplit\linux.img`. A loop device presents that file to ext4. The first boot installs Alpine from a pinned minirootfs. Subsequent boots reuse the installation. The [test process](session) replaces normal distro startup for this experiment. [Shutdown](finish) pivots to RAM, unmounts ext4, runs read-only e2fsck, detaches the loop device and unmounts NTFS before powering off.

NTFS supplies the persistent allocator for both systems. The Windows filter and Linux linear mapping only shift addresses. This experiment has no separate Unsplit block allocator, online partition resize or Windows dm-thin implementation. The design assumes one active OS at a time.

On a separate inspection copy, the test adds a 4 KiB synthetic hibernation header to `hiberfil.sys`. The initramfs must report [NTFS probe status 14](https://manpages.ubuntu.com/manpages/noble/en/man8/ntfs-3g.probe.8.html) before any mount. This exercises the refusal path without suspending a real Windows session.

## What the counts mean

Each Linux boot discards unused ext4 blocks and measures both volumes. The lab reserves `ext4 available − NTFS3 available + Windows reserved` KiB as unwritten ext4 extents. This reduces the available count and limits actual writes, including the root user's writes. The extents require some metadata but avoid writing the entire reservation into the sparse image. A separate allocated 1 GiB file stays on NTFS for potential recovery. This test never needed to release it.

| Last Windows reading | Windows available, KiB | Next ext4 available, KiB | Difference, KiB |
| --- | ---: | ---: | ---: |
| W1 before Linux installation | 70,474,156 | 70,493,288 | +19,132 |
| W2 after Windows deletion | 70,411,576 | 70,436,624 | +25,048 |
| PE after pressure allocation | 163,840 | 163,404 | −436 |

These samples straddle shutdown, boot and filesystem activity. The verifier allows 64 MiB difference across desktop shutdowns and 12 MiB in the offline PE test. It separately checks the measured ext4 limit against the current NTFS3 count and Windows reserve within 8 MiB. Discard completion can lag deletion, so the cleanup test waits up to ten seconds and checks the exact sample it prints.

[Budget.lean](Budget.lean) proves the ideal reservation formula and one-for-one increases when capacity permits. Its safety theorem assumes a minimum 32 MiB margin, admission within 8 MiB of that margin, at most 8 MiB of extra writes and spending within the ext4 limit. Under those assumptions at least 16 MiB remains. The assumptions are explicit. The proof does not establish those bounds for the kernels, the driver, the shell scripts or other workloads.

## Reproduce

The fast checks need Python 3.12 and Lean 4.16.0. Run them from `unsplit/windows/`.

```sh
python3 -B -m unittest -v test_native.py
lean Window.lean
lean native/Budget.lean
```

For the guest run use the [Windows media, kits and Ubuntu tools](../README.md#reproduce), plus `swtpm`, `busybox-static`, `cpio`, `dmsetup`, `e2fsprogs`, `ntfs-3g`, `systemd-boot-efi` and `zstd`. Use a regular account with KVM access on x86-64, four vCPUs, 6 GiB of guest RAM and room for sparse files. Allow roughly 65 GiB of temporary storage. Supply the [Alpine 3.22.8 x86-64 minirootfs](https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/x86_64/alpine-minirootfs-3.22.8-x86_64.tar.gz) and a matching readable Ubuntu kernel and module tree. The runner pins the ISO, both kits and Alpine by SHA-256. The tested Ubuntu kernel was 6.8.0-31-generic with Zstandard-compressed modules.

```sh
python3 -B native_lab.py windows.iso sdk.nupkg wdk.nupkg \
  alpine-minirootfs-3.22.8-x86_64.tar.gz \
  runtime/boot/vmlinuz-6.8.0-31-generic runtime/lib/modules/6.8.0-31-generic
```

The image build and KVM stages of the recorded run were executed separately to give only the isolated VM runner access to KVM. Each guest has a 15-minute timeout. The normal launcher removes its private work directory on exit. No Microsoft images, signing keys or generated binaries are included here.

## Limits

The reserve is a file that a privileged user can remove. The startup adjustment is not crash-atomic. The lab controls all writers, uses a fixed partition layout, disables Secure Boot and turns off Windows hibernation. Concurrent writers, metadata exhaustion, a full host backing store, fragmentation, Windows updates, real sleep and resume, sudden power loss and BitLocker remain untested. The Windows exhaustion case runs in PE so a nearly full system disk cannot strand the installed desktop during the test. This leaves desktop behavior at zero free bytes open. No timing in this lab establishes native performance.
