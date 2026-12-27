# Implementation record

The [Windows preview](installer/README.md) provides disk inspection, migration estimates, Mint media preparation and verified export of idle trial images. The [11M hardware test](diagnostic/results.txt) and historical migration steps below describe separate research builds. The Windows app cannot perform a physical migration.

The release target is one conventional Windows installation and multiple Linux installations on a personal x86-64 UEFI PC. An authorized administrator on either side is trusted with all files. The [release gates](ROADMAP.md) apply to production.

## What the source preview implements

- [Read-only assessment](docs/MANAGER.md) for Windows and Mint. Report Windows and EFI space shortfalls, preserve firmware settings and refuse automatic unlock on unqualified hardware.
- [Encrypted desktop experiment](research/bridge/README.md) with a policy refusal control, offline copy and verification, Mint Cinnamon and Ubuntu GNOME. Review [failures and test coverage](research/bridge/results.txt).
- [Shared space guard](research/bridge/guard) with an emergency allocation and protected reservation. Exercise exhaustion and recovery on a small sacrificial filesystem.
- Private VM generations covering disk, virtual firmware, menu and software TPM state. Test rollback and [1,000 process exits](manager/fault-results.txt) on synthetic files.
- [Disk-layout rehearsal](manager/rehearsal.txt) using newly created images. Check a complete backup, NTFS growth, replacement recovery sentinel, preserved OEM stand-ins and full restore.
- [Migration model](manager/Migration.lean) with explicit assumptions, guarded reclaim, staging arithmetic and 256 Python comparisons and 256 shell comparisons.
- [Independent kit](qualification/README.md) with file tests, performance measurement and checks for missing evidence. No physical machines qualify from this work.

## First physical trial

The owner has designated the GU604VI as a development machine. Minimize recovery time. An owner-run test cannot establish independent qualification.

1. Start with read-only inventory. Compare the installed kernel and initramfs sizes with available EFI space. Check which storage drivers are present in early userspace. The VM's 80 GiB image and its boot files are fixture-specific.
2. The [removable diagnostic](diagnostic/README.md) passed [three virtual tests and one physical boot](diagnostic/results.txt). On the GU604VI, all nine checks passed, including driver registration and detection of seven partitions on one NVMe namespace. Leave the internal boot order, ESP, partitions, protectors and firmware keys alone.
3. The original Mint installation booted via its internal Ubuntu entry, Windows reached PowerShell and Mint subsequently returned. The [Windows baseline](diagnostic/results.txt) shows a healthy, fully decrypted NTFS system volume with more free space than the preliminary staging estimate. Windows RE is registered on partition 4. Preserve it and all OEM partitions.
4. In [RAM storage check 02](diagnostic/results.txt) the NTFS3 image passed on the GU604VI and matched all three VM readings. The separate Mint ntfs-3g trial returned no space. Keep that path blocked. Accounting for the ext4 journal up front restored the starting free space in each of 300 synthetic cycles.
5. Both physical boots of [USB persistence check 03](diagnostic/README.md#usb-persistence-check-03) passed. The second verified the entire 32 MiB sample before deletion and TRIM. Free space inside the test image returned to the [initial value](diagnostic/results.txt). The original Mint installation booted again. A virtual clock eight hours ahead reproduced the offline timestamp warnings. Resolve early boot time handling and retest on disposable media before writing to installed storage.
6. [Alpine USB boot 04](diagnostic/README.md#alpine-usb-boot-04) passed both boots on the GU604VI and in QEMU. QEMU also passed four refusal tests. After the return to Mint, [read-only inspection](diagnostic/results.txt) confirmed the pinned Alpine root, the full 32 MiB sample checksum and both photographed prefixes. Both ext4 images passed without timestamp warnings. The temporary system clock correction applies only to this paired test.
7. The [Ubuntu desktop test 05](diagnostic/README.md#ubuntu-desktop-test-05) saved Lagoon by timer and displayed it after a power-off on the GU604VI. Read-only inspection from Mint confirmed the checksum and both ext4 checks. The picker did not register keyboard input. The second text result was not captured.
8. [Shared space test 06](diagnostic/README.md#shared-space-test-06) passed with keyboard option 2. [Windows check 07](diagnostic/README.md#windows-check-07) and the return to Mint confirmed matching disk identities, USB image hashes and clean ext4 checks. Windows hibernation still needs attention.
9. The owner chose a [private copy trial](diagnostic/README.md#mint-copy-trial-08) on the Windows volume without an independent backup. This exception applies only to trial 08. The first boot reached a text login and the original Mint booted normally afterward. The [repaired USB boot](diagnostic/results.txt) reached an active Cinnamon desktop from the completed Windows-hosted image. A synced user file landed only in RAM. Verify a return to Windows. Track the failed live ISO check and nested OverlayFS container starts separately. Keep the internal boot path unchanged. The installed Mint kernel and full initramfs exceed free EFI space by 8.49 MiB. The compact USB image fits the estimated budget. Measure a USB-independent build and test updates and rollback before installation.

10. The [internal persistent trial](diagnostic/README.md#internal-persistent-trial-09) adds a three-choice first menu through GRUB on partition 5. The paired EFI executable lives on that same partition, outside the ESP. The original Mint and Windows entries, saved default, firmware settings and EFI files remain intact. Retain partition 5. The lab passed all three routes and persistence across boots with Mint's shim and GRUB, using a test application for the Windows route. On the physical laptop, ordinary and direct reads matched the saved digest after a [verified reboot](diagnostic/results.txt). The SanDisk was present. Check Windows volume health, image access and return to Linux with USB absent, then verify the original GRUB route.

11. [Windows check 10](diagnostic/results.txt) opened the Mint image. The initial bitmap warning did not recur on the follow-up Windows snapshot scan. Preserve both results. Check free space again before the next USB-free boot, verify the saved sample after the Windows round trip and repeat Windows checks if the warning recurs. Retain the original partitions.

## Conditions for migration

Obtain current Windows and Linux reports and verify disk identity offline. Stop on insufficient space. Preserve Secure Boot, Setup Mode and factory keys. An unencrypted Windows installation needs positive confirmation. Encrypted operation requires a qualified Secure Boot configuration, a tested independent recovery method and a reversible, independently reviewed enrollment procedure.

Retain the original Linux partition and boot entry throughout migration and verification. Require a verified full backup and restoration test. Reclamation needs separate explicit confirmation after acceptance. If standard Windows RE sits between Windows and Mint, first verify its identity and the relocation and recovery procedure independently. Preserve OEM partitions. A recovery partition type or path alone cannot meet those requirements.

The preview implements no physical installation, recovery partition relocation or reclaim command. Do not run its guest scripts on a physical computer. Retain earlier source previews for comparison. Reverting source code cannot recover lost files.
