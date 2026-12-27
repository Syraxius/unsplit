# Unsplit storage and boot research

## Explore the research boot menu

Developers on Linux can [run the optional QEMU demo from source](../installer/README.md#boot-menu-demo-for-developers). The Unsplit GRUB menu runs in a window. Explore settings or choose an OS to reach a simulated destination. Closing the VM discards its disks and settings.

![The Unsplit GRUB menu in QEMU with Windows 11, Linux Mint, original GRUB and firmware options](../docs/boot-menu.png)

A separate [one-disk VM test](../docs/RELEASE.md#optional-mint-live-boot) reached the real Mint 22.3 live desktop by booting a verified ISO on NTFS through GRUB. It used no attached installation media. The Windows preview leaves this boot step to the lab.

**Keep storage experiments in disposable VMs.** The boot and migration sources are for research and review. Never run guest provisioning scripts or install the test driver on a real PC. There is no general-purpose boot installer. Production use and anti-cheat compatibility are unqualified.

## Research direction

In the shared-space research prototype, one conventional Windows installation owns the outer NTFS volume. Each Linux root is a separate sparse ext4 image on that volume. A signed Linux kernel starts its early userspace, opens the selected image and hands control to that distribution. One OS runs at a time. Windows can boot through its usual boot manager without an Unsplit storage driver in the new lab. Files belong to their respective systems. Shared capacity alone does not deduplicate data.

- [Management preview](../docs/MANAGER.md) — Compare Windows and Linux reports, calculate staging shortfalls and rehearse a seven-partition restore using regular files.
- [Mint migration verifier](../docs/EQUIVALENCE.md) — Read this boot's automatic report with `unsplit equivalence status --text` on new private trial builds, or compare offline trees and boot observations manually.
- [Encrypted desktop lab](../research/bridge/README.md) — Windows 11 opened both sparse images and passed read-only CHKDSK after six checked desktop boots and again after eleven with BitLocker and Secure Boot enabled. The VM imported a synthetic Mint 22.3 Cinnamon root offline and retained Ubuntu GNOME. The [run record](../research/bridge/results.txt) includes failed boots and outstanding recovery work.
- [Encrypted handoff](../research/bitlocker/README.md) — Two complete VM runs used Secure Boot and an emulated TPM. The shared run exercised two 80 GiB logical Linux roots on one encrypted 80 GiB virtual disk. Windows verified the five Linux handoffs, sparse attributes and a read-only CHKDSK. See the [transcript](../research/bitlocker/shared-results.txt).
- [Space under pressure](../research/bridge/pressure.txt) — On a small Linux-only disk, ext4 reached zero available KiB while NTFS retained 261,776 KiB. Sentinel checks passed on both sides. The margin is experimental.
- [Ubuntu Desktop](../research/desktop/README.md) — GNOME and Calculator ran from persistent ext4 with both signed kernel builds. The file checksum survived switching back and each shutdown passed the offline check. This separate VM used unencrypted NTFS. [Desktop evidence](../research/desktop/results.txt).
- [Independent lab kit](../qualification/README.md) — Local, redacted inventory and a file test for spare machines. A 32 MiB sample survived the three Ubuntu VM sessions. No hardware has qualified.

For the fast checks on Linux with Python 3.12, a C compiler and OpenSSL development headers, run `./check.sh`. Add `--lean` to check six models with Lean 4.16.0. Run `python3 -B verify_release.py` to test the extracted source and rebuild the ZIP. These checks need no Windows media, virtual disk or administrator access. See [release instructions](../docs/RELEASE.md).

## Original M1–M5 experiments

[Install and recover the original lab](../windows/INSTALL.md) · [Test evidence](../windows/managed-results.txt)

The original installer uses a different disk layout and a Windows test filter. Its recovery feature keeps the last checked session and discards all changes made during an interrupted session, including saved files. A [1,000-exit test](../windows/fault-results.txt) exercises its checkpoint writer using synthetic files.

**Windows 11 and Alpine Linux have booted from the same disposable UEFI disk.** Windows uses NTFS directly. Linux uses ext4 in a sparse file on that NTFS volume. Writes on either side reduce the capacity left for the other OS. The partition boundaries and logical filesystem sizes stayed fixed.

| Lab milestone | Evidence and limits |
| --- | --- |
| M1 · Boot | The installed Windows desktop ran with the test-signed disk filter. Linux ran its test process as PID 1 from the installed ext4 root. Both used the same 80 GiB mapping in QEMU/KVM. |
| M2 · Shared allocation | Microsoft's NTFS driver and Linux NTFS3 used the same on-disk allocation bitmap on alternating boots. Windows saw the Linux image grow and shrink. Linux gained space after a Windows deletion. This layout needs NTFS on the outside. |
| M3 · Space limits | In the low-space test, Windows PE reported 163,840 KiB available. Linux admitted 163,404 KiB. Both rejected oversized requests. The Linux test reached zero available blocks, verified a checksum, reclaimed space and passed an offline ext4 check. This is a measured handoff with a tolerance. Exact counts and safety across all workloads remain open. |
| M4 · Recovery | The host keeps the committed disk and TPM state separate from each boot's working copy. Recovery checks the committed files before discarding an interrupted copy. This costs additional host storage and startup time. |
| M5 · Installation | The lab CLI installs both systems, runs repeatable boots, removes the Linux image and restores the original Windows UEFI fallback loader. The Windows test filter remains necessary for the shifted SATA layout. |

[Dual-boot procedure](../windows/native/README.md) · [Boot and capacity evidence](../windows/native/results.txt) · [Windows driver](../windows/README.md) · [Linux block pool](../pool-results.txt) · [Nested boots](../firmware-results.txt) · [Linux capacity tests](../results.txt)

The original harness deploys a Windows evaluation image in Audit Mode and a minimal Alpine root. That harness leaves Secure Boot and BitLocker to the separate driverless experiment. Physical recovery, anti-cheat compatibility and performance remain open.

## Two ordinary block devices sharing one data pool

```text
               ext4                         NTFS
                 |                            |
        logical disk 1               logical disk 2
           256 MiB                      256 MiB
                 |                            |
                 +----- Linux dm-thin --------+
                            |
           256 MiB shared data + 16 MiB metadata
```

The [pool guest](../pool.init) maps each pair of disk ID and logical chunk number to a physical chunk. The two volumes can both use sector zero without overwriting each other. The kernel allocates 64 KiB chunks as needed, routes subsequent I/O through that mapping and reclaims unused chunks on discard. It also maintains the persistent map and its own free-space records. No outer filesystem or file-backed volume participates in this data path inside the guest.

The [Linux thin provisioning driver](https://docs.kernel.org/admin-guide/device-mapper/thin-provisioning.html) already implements this mechanism, including metadata commits on flush and force-unit-access requests. Reusing it avoids writing a new allocator or recovery system. An inner journal alone cannot recover a lost mapping between logical and physical blocks.

### What the pool test proved

A normal FAT32 boot partition sits outside the pool. A writable UEFI setup boot creates both filesystems. The lab writes and releases 160 MiB on each in turn. Neither volume changes size. Values below are rounded from [the pool counters and filesystem reports](../pool-results.txt).

| Event | Pool free | ext4 available | NTFS available |
| --- | ---: | ---: | ---: |
| Both roots installed | 216.5 MiB | 216.5 MiB | 251.1 MiB |
| ext4 wrote 160 MiB | 56.6 MiB | 56.5 MiB | 251.1 MiB |
| ext4 deleted and trimmed | 216.6 MiB | 216.5 MiB | 251.1 MiB |
| NTFS wrote 160 MiB | 56.6 MiB | 216.5 MiB | 91.1 MiB |
| NTFS deleted and trimmed | 216.6 MiB | 216.5 MiB | 251.1 MiB |

The same capacity served both filesystems. After the NTFS write, ext4 still advertised 216.5 MiB even though the pool had only 56.6 MiB left. The script reports the common pool count separately. It does not change what applications can allocate. The pool count is an upper bound on new physical allocations, not a promise of writable file bytes. Metadata overhead, partially used chunks and pending I/O all matter.

Four cold boots then start Linux from either logical disk through UEFI and legacy BIOS. The test harness selects a root via a virtual disk serial number. The initramfs opens the existing map, activates the selected volume read-only and runs PID 1 from that filesystem. The pool driver requires write access to the data device even in read-only metadata mode, so the harness gives each VM a fresh, private copy of the provisioned disk. The original stays intact.

### Existing equivalents and missing pieces

| Approach | What exists | Implication for this project |
| --- | --- | --- |
| [Linux dm-thin](https://docs.kernel.org/admin-guide/device-mapper/thin-provisioning.html) | A persistent thin block mapper in the Linux kernel | Works in this lab. A Windows loader and driver would also need to understand the mapping for native dual boot. |
| [SPDK logical volumes](https://spdk.io/doc/logical_volumes.html) and [Blobstore](https://spdk.io/doc/blob.html) | Thin logical volumes on a persistent block allocator in user space | An option behind a storage controller or service. Something must run it while either OS is active. |
| [Windows Server Storage Spaces](https://learn.microsoft.com/en-us/windows-server/storage/storage-spaces/deploy-standalone-storage-spaces) | Pooled, thin virtual disks | Microsoft excludes hosting Windows itself on a standalone storage space. |
| [NVMe namespaces](https://nvmexpress.org/wp-content/uploads/NVM-Express-NVM-Command-Set-Specification-1.0e-2024.07.29-Ratified.pdf#page=57) | A controller can expose multiple logical disks. [Thin provisioning is optional](https://learn.microsoft.com/en-us/windows/win32/api/nvme/ns-nvme-nvme_identify_namespace_data). | The controller must actually share backing capacity and implement deallocation. Namespace support alone does not establish either property or synchronize filesystem counters. |
| [Ventoy Windows VHD boot](https://ventoy.net/en/plugin_vhdboot.html) and [Linux vtoyboot](https://www.ventoy.net/en/plugin_vtoyboot.html) | Firmware-compatible boot from disk images | The Linux instructions require fixed-size VHD/VDI. Image boot alone supplies no common allocation limit. |

Booting Windows directly from a dm-thin volume would require an early loader and a [boot-start storage driver](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/installing-a-boot-start-driver) that understand its changing block map. The current Windows driver translates only a fixed range. The nested design delegates dynamic allocation to NTFS. A firmware-only adapter stops working at the end of UEFI boot services. Hardware or a persistent virtual controller could instead expose two standard disks, for example [two NVMe namespaces](https://www.qemu.org/docs/master/system/devices/nvme.html). That alternative needs a separate performance and compatibility test.

Whichever route is chosen, the first product milestone should be safe behavior at low space. Reserve room for recovery and enforce capacity at allocation time. Test exhausted data and metadata separately, crash recovery, stale mappings and the next OS boot. A driver that merely changes the displayed free bytes cannot prevent failed writes.

## Booting one filesystem inside another

| Inner Linux root | Outer storage | UEFI (OVMF) | Legacy BIOS (SeaBIOS) |
| --- | --- | --- | --- |
| ext4 | NTFS | Passed | Passed |
| NTFS | ext4 | Passed | Passed |

The [firmware test](../firmware.sh) makes two new GPT disk images. Each has a 128 MiB FAT32 EFI System Partition and a 256 MiB data partition holding a sparse, 320 MiB `system.raw` file. These tiny sizes are test fixtures. The boot assets remain outside the shared space.

1. **Firmware loads standard boot files.** UEFI starts a [unified kernel image](https://www.freedesktop.org/software/systemd/man/257/systemd-stub.html) at `\EFI\BOOT\BOOTX64.EFI` using a fresh variable store. Legacy BIOS starts Syslinux via the test disk's boot sector. Both load the same kernel and initramfs directly from disk. The firmware test uses no QEMU kernel injection.
2. **Linux discovers each layer independently.** The [early boot program](../firmware.init) probes the outer filesystem, mounts it and exposes the raw file via a [loop device](https://man7.org/linux/man-pages/man4/loop.4.html). It probes the inner filesystem, mounts it, then runs `switch_root`. A program stored on the inner filesystem checks that it is PID 1 and verifies the actual root mount.
3. **The test verifies persistence across boots.** Each disk gets a writable provisioning boot. An 8 MiB write increases the host file's allocation by about 8 MiB in each direction. Deletion and discard reclaim about 8 MiB. Two fresh VMs then start from the same disk, attached read-only, one per firmware type. Both must run the check program from the inner root.

For an existing PC, preserve the existing boot manager, default boot order, recovery partitions and fallback loader. Use a separate EFI file and a selectable standard boot entry. The lab uses the [UEFI fallback path](https://uefi.org/specs/UEFI/2.11/03_Boot_Manager.html) and legacy boot code only on blank test disks. A production Linux image would also need a trusted boot chain and suitable filesystem semantics for the installed distribution.

Windows can retain its [normal boot path](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/bcd-system-store-settings-for-uefi?view=windows-11) on an outer NTFS volume. Booting Windows itself from NTFS inside ext4 is a separate challenge. The Windows loader and early storage stack would need access to that file across the [end of UEFI boot services](https://uefi.org/specs/UEFI/2.11/07_Services_Boot_Services.html). A firmware-only virtual disk cannot supply the running OS with storage.

### Minimal storage interface

Each virtual disk is one ordinary sparse file. Byte offset `n` on the disk maps to byte offset `n` in the file. There is no extra header, block map, journal or per-write framing in the adapter. The host filesystem owns physical allocation. The inner filesystem owns its own files, allocation rules and recovery. Each OS still needs drivers for every layer it must access.

- Preserve read/write errors, ordering and [durability requests](https://docs.kernel.org/6.0/block/writeback_cache_control.html) all the way to the device. A journal can only recover writes the storage stack has actually persisted.
- Map discard to releasing file ranges when supported. Verify reclamation by observing allocated blocks. A successful trim request alone cannot guarantee space was returned.
- Keep exclusive writer ownership and capacity management separate from the byte mapping. A reliable product must limit allocations before outer storage is exhausted, account for metadata and pending writes, and recover after interrupted handoffs. The reservation in experiment B only tests one approach for ext4.

## Capacity experiments

The separate [capacity guest](../guest.init) simulates alternating OS sessions by unmounting and remounting volumes.

### A. Two volumes on one pool

Two 1 GiB volumes share a 1 GiB Linux device-mapper thin pool with separate metadata. NTFS and ext4 each keep their original size. The kernel assigns 64 KiB chunks on demand. In the recorded run, writing 128 MiB to NTFS took the pool from 875 to 2,941 allocated chunks. The free space reported by ext4 stayed at 980,372 KiB. Deleting 64 MiB on ext4 freed logical space immediately, but pool usage fell only after trim.

The [kernel thin provisioning target](https://docs.kernel.org/admin-guide/device-mapper/thin-provisioning.html) provides the basic mechanism. Neither filesystem has enough information to infer the other's usage. If physical space runs out, the [thin pool can queue or fail writes](https://man7.org/linux/man-pages/man7/lvmthin.7.html) while a filesystem still advertises free space.

### B. Keep Windows on NTFS and put ext4 in a sparse file

Here NTFS owns the storage. A 320 MiB file on a 256 MiB NTFS volume holds ext4. Its unwritten regions take very little space. [Linux NTFS3 supports sparse files](https://docs.kernel.org/filesystems/ntfs3.html), and [Buddy Linux](https://github.com/antonio-petricca/buddy-linux) provides prior art for native Linux boot from loopback files.

On each simulated Linux start the lab trims unused ext4 space, reads both free-space counts and uses [fallocate](https://man7.org/linux/man-pages/man1/fallocate.1.html) to reserve the difference plus a test margin on ext4. The reservation uses unwritten extents, so ext4 counts them as occupied without writing the whole amount to NTFS. In the recorded run a roughly 129 MiB increase in the reservation coincided with only 72 KiB of additional backing storage. Linux writes grow the allocated portion of the image. Deletions can give it back through discard. Both filesystem sizes stay fixed.

| Event | NTFS available, MiB | ext4 available, MiB |
| --- | ---: | ---: |
| Initial reservation | 250.9 | 234.9 |
| NTFS wrote 129 MiB while ext4 was offline | 121.9 | 234.9 |
| Recalculated reservation | 121.8 | 105.9 |
| Wrote 64 MiB on ext4 | 57.8 | 41.9 |
| Deleted that file and requested trim | 121.8 | 105.9 |
| Filled ext4 until a write returned ENOSPC | 15.9 | <0.01 |
| Cleaned up the fill, deleted 128 MiB on NTFS and recalculated | 249.6 | 233.7 |

Both sentinel files passed checksum checks at the full point and after remounting. The ext4 read-only consistency checks passed. The 16 MiB target margin is arbitrary. Journal and metadata growth consumed some of it. This technique adjusts Linux's available count and a file appears to use the balance, so some disk usage tools will give confusing results.

## What would justify a product?

See the [acceptance checklist](../ROADMAP.md). The largest unresolved storage question is whether a safe reserve survives delayed writes, metadata growth, fragmentation and interruptions on real hardware. A user-space reservation can be removed and is vulnerable during replacement. A complete solution also needs independent verification of the trust chain and a tested way back to Windows.

## Reproduce the lab

Run `./run.sh --pressure` with the same kernel inputs as the capacity test below to exercise the encrypted lab's reservation function on unencrypted NTFS. It uses 1.5 GiB of guest RAM, KVM when accessible and software emulation otherwise. It deliberately reaches an ext4 out-of-space error, checks the outer margin, trims the image and tests recovery of the available count after an offline deletion.

Run `./run.sh --pool` for the direct block pool experiment. It uses the firmware test dependencies below and ends with `Block pool lab passed`. All disk images are temporary. Never run `pool.init` on a host.

Run `./run.sh --firmware` for the boot tests or `./run.sh` for the capacity tests as a regular user on Ubuntu 24.04 x86-64. The tested guest was the Ubuntu 6.8.0-31 generic kernel with matching modules and extra modules. The launcher expects the Ubuntu kernel configuration, Zstandard-compressed modules, static BusyBox and the standard Ubuntu x86-64 dynamic loader. It uses tools from `busybox-static`, `cpio`, `dmsetup`, `e2fsprogs`, `ntfs-3g`, `qemu-system-x86` and `zstd`. The guest uses 768 MiB of RAM. No KVM access is required.

For firmware tests, also install `ovmf`, `seabios`, `systemd-boot-efi`, `binutils-x86-64-linux-gnu`, `syslinux`, `syslinux-common`, `fdisk`, `util-linux`, `mtools` and `dosfstools`. Each firmware run uses disposable files and its own copy of the OVMF variables. A complete run ends with `Firmware lab passed`.

By default the script looks for the running kernel image and modules. If the kernel image is unreadable, supply a readable, unpacked Ubuntu kernel and the directory containing its matching `kernel/` module tree. For example, after unpacking the three matching Ubuntu kernel packages into a temporary directory called `runtime`, use

```sh
./run.sh --pool runtime/boot/vmlinuz-6.8.0-31-generic runtime/lib/modules/6.8.0-31-generic
./run.sh --firmware runtime/boot/vmlinuz-6.8.0-31-generic runtime/lib/modules/6.8.0-31-generic
./run.sh runtime/boot/vmlinuz-6.8.0-31-generic runtime/lib/modules/6.8.0-31-generic
```

The launcher creates a temporary initramfs and uses QEMU with no host block devices, shared directories or networking. The firmware mode partitions temporary files. The capacity mode uses RAM-backed volumes and deliberately triggers a full-disk error before printing `Lab passed`. Never source or run either guest init script on a host.
