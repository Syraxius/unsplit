# Paired Windows migration pilot

The paired build contains a private firmware menu, kernel, offline tools, disk identity and image identity. Keep the installer and its kit private. The source ZIP excludes them. A normal build without a kit offers planning, ISO verification and image inspection. The private build is unsigned, has write access and is unqualified for general use.

## Scope

One paired GU604VI, a single GPT NVMe disk with 512-byte logical sectors, Windows 11 x64 on unencrypted NTFS, Secure Boot already off, and Linux Mint 22.3 with one clean ext4 root and the pinned 7.0.0-44-generic kernel. There must be no other data mounts or encrypted mappings. Neither firmware trust settings nor BitLocker are changed. Keep AC power connected. Back up important data and prepare independent Windows recovery media before trials.

The installer copies into a 128 GiB sparse image. Initial usage must be under 115.2 GiB and Windows must have 170 GiB free after hibernation is off. The two Mint installations diverge after the first boot.

### Shared capacity

With a paired Mint initramfs, Unsplit checks the installed archive against the builder's digest and passes the checked root to Mint's device discovery scripts. The system still uses the paired kernel. If the archive changes the loader falls back to its built-in path. Check `/run/unsplit-mint-start` for the Mint handoff and `/run/unsplit-gpu-status` for display controller readiness. The bounded wait runs before gpu-manager and discovers devices on each boot. This cannot guarantee that every monitor negotiates a mode in time.

Use a matching paired build. Installing the Windows application alone does not replace an already deployed boot image. The fixed-size upgrade below targets alpha.15 only. Do not use it to reinstall or reverse a shared-capacity pair.

The paired loader grows the checked image and its ext4 filesystem to the whole GiB below the size of the Windows partition minus 42 GiB. It can grow again after reclamation. It never shrinks ext4. Unsplit chooses this margin for Windows and filesystem overhead. Windows can still spend that space.

At each Mint boot the loader trims large unused ranges, then adjusts a protected file of unwritten ext4 extents to limit allocations to the current NTFS budget. The file contributes to the used column of df. Its length does not represent private Linux data. ext4 overhead and privileged blocks also affect the figures. See /run/unsplit-capacity for the boot measurements. A privileged process can bypass the protection. Avoid writing to the outer mount. The margin is experimental and does not guarantee recovery from power loss or NTFS exhaustion.

The alpha.15 upgrade requires a matching kit, accepted menu, completed reclamation and verified shutdown. Choose Manage Mint, then Manage Mint and bootloader, then Enable shared space. The elevated commands `--check-capacity` and `--enable-capacity` inspect and apply that same update. The installer saves the previous boot programs and installs a separate kernel image before switching the menu. Keep an independent backup of the old image. Reverting only the boot programs after growth would leave a size mismatch.

To prepare an upgrade from a trusted v2 kit, run `PYTHONPATH=diagnostic python3 -c 'from pathlib import Path as P; from migration_kit import upgrade; upgrade(P("old-kit"),P("new-kit"),P("mint-initrd.img").resolve())'` in the isolated builder. For fresh kits supply `--mint-initrd` to migration_kit.py. Use the exact trusted initrd for the pinned kernel. The loader verifies its digest, uses its driver discovery and initramfs-tools handoff in RAM, and retains Unsplit's checked storage mounts and shutdown environment. A mismatched or absent archive falls back to the paired startup path. This does not reload early CPU microcode. The display readiness check runs ahead of gpu-manager and times out rather than requiring an external display.

### Manage an accepted installation

For an expanded alpha.18 installation use `previous=P("kit18"), previous_name="mint-v18.efi"`. The builder pins that exact loader and its matching menu. The shutdown hook keeps a busy virtual sysfs mount in the shutdown environment while it unmounts and verifies the image.

For an already expanded alpha.17 installation, pass the trusted alpha.17 kit directory as `previous=P("kit17")` to the same upgrade function alongside the original fixed-size kit and pinned initramfs. The builder verifies both pairings. Manage Mint offers **Update Mint startup** only for the embedded predecessor. This uses the same inspection and commit commands as the capacity upgrade. The installer saves the shared boot files separately and keeps the original fixed-size backup. The old shared loader remains in place until the new menu and kernel pass verification.

If shutdown stops after verifying the session, check the paired Windows folder for a `stop09-*.txt` file with the step and exit code. It may be missing if Windows storage was already detached or unwritable. Keep the session marker intact pending independent checks of both filesystems.

Use Manage Mint and bootloader. Uninstall Mint defaults to detaching the image. Type the displayed name including spaces and confirm. Permanent deletion is a separate option that bypasses the Recycle Bin. Removing the last image offers bootloader removal separately. Reattach existing Unsplit image accepts the retained image or a trusted matching .ext4 export after deletion. The original pairing and receipts must remain intact. Image identity checks cannot establish that an imported backup is trustworthy.

To remove only the bootloader, first select Windows Boot Manager directly in firmware. The app verifies that route, puts Windows first and removes the paired EFI programs and firmware entry. It retains settings, known backups, the pairing record and any retained image. Restore bootloader recreates the paired menu and attached entry. Other installations or unknown boot files block removal. Removing the Windows app alone has no effect on these assets.

## First physical test on a disposable PC

Only the test operator with the owner's authorization may use the private first-test build. It exists to test the installer before independent hardware qualification. Keep the public build and the normal review flow unchanged. The trial may lose original Mint, OEM recovery access and the entire Windows installation. It leaves no automatic undo.

Build and verify with both `--migration-kit` and `--hardware-trial`. Keep all artifacts private. The installed app's `--reclaim-trial` accepts only redirected input and output in an already elevated process. Two lines acknowledge the first physical test and deletion of original Mint. Review the plan emitted by the installer against the approved disk and expected growth. The final confirmation binds the move and expansion to the SHA-256 of the paired layout fingerprint, a newline and the exact plan encoded as UTF-8. Close the input stream after the confirmation. Missing, reordered or additional lines and a different plan prevent the operation. This invokes the same review and reclaim actions used by the Windows interface.

For a vendor configuration, inspect the migration journal values `OemToolBefore`, `OemToolRegistered` and `OemToolFinal`. Each records the Windows and recovery XML states in that order. A disabled or unknown menu link requires investigation. The indicator does not establish that the tool launches. The installer still requires matching recovery files and working registration references. The interval between DiskPart calls follows [Microsoft's scripting guidance](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/diskpart-scripts-and-examples).

## Test one boundary at a time

1. **Setup and review.** Install the paired Setup. Open **Migrate Mint** and select the original Mint partition. Review as administrator. Stop here to inspect the plan without staging. Setup and repair never schedule a reboot.
2. **Prepare migration.** The confirmation covers the EFI files, one-time firmware entry and turning off Windows hibernation and Fast Startup if needed. The app verifies the EFI partition and both existing bootloaders. It writes a single-use approval lasting 24 hours. Decline the restart prompt to inspect staging or roll it back. An unrelated pending firmware boot prevents staging.
3. **Migrate offline.** Restart normally. The one-time screen previews the source and destination for 15 seconds, then starts automatically. Press Enter on **Start copy now** to begin immediately. An arrow key cancels the timer. Select **Restart** to skip copying and return to the usual boot order. Reopen Unsplit in Windows to requeue a skipped copy. The loader protects the original partitions, checks the Windows volume, original Mint and approval, then copies to a new file. It reopens both filesystems read-only and compares checksums, metadata, hard links, installed kernels and packages. Only a checked copy gets a completion record. The loader starts that copy with persistent writes. Firmware and the original Mint entries remain available.
4. **Verify the desktop.** Check both displays, files and applications. Create a distinctive file in home. Shut down normally. On Windows, open the migration review again. The app checks the closed session, completion record, clean ext4 superblock and image identity. Use **Queue one boot** again to check persistence before accepting. After another clean shutdown, **Keep boot menu** puts Unsplit first. The original boot entries remain. The Windows-only path lacks a live baseline from the old desktop, so the automatic report cannot certify complete hardware equivalence.
5. **Rollback before reclamation.** Choose **Roll back** to withdraw Unsplit's exact firmware entry and pending approval and remove unchanged staged boot files. You can restore hibernation if staging disabled it. The image, partial work and any edited settings remain. Uninstalling the app alone leaves boot files and the image in place. Retain the exact paired installer to manage them.
6. **Reclamation is a separate destructive operation.** Stop before this step until independent WinRE testing has passed on spare hardware. Review requires an accepted menu, a checked shutdown, a matching original root header, a recognized active recovery partition, sufficient servicing space and unchanged protected partitions. A header match cannot prove there were no changes to user files. Verify which copy contains your current work. Use the recovery review to inspect the proposed operation. It requires explicit independent-test and recovery acknowledgments, a typed deletion phrase and a final confirmation.

### Recovery support and limits

The administrator review checks recovery before offering the copy. An unsupported recovery layout still permits a separate migration with both installations retained. The paired layout has Windows, active WinRE and original Mint in that order. The review matches REAgentC, the running Windows boot entry and both recovery ramdisk references to the same NTFS volume. The replacement uses the larger of 2 GiB and the original recovery size. It ends exactly where original Mint ended. C: gains the space between its old end and the new recovery volume. The gap and both trailing partitions stay in place.

The pilot accepts a WinRE image, boot.sdi and ReAgent.xml. It also recognizes ReCustomization.xml, SrSettings.ini, an empty Windows backup marker and the optional Recovery\Logs\Reload.xml file observed after a WinRE boot. The installer preserves and verifies that file. Other log files and redirected folders stop reclamation. It does not infer safety from a partition name, manufacturer or free-space estimate. Unknown recovery files, unexpected directories, redirections, extra file streams or insufficient space stop reclamation. The system metadata directories are excluded from migration. An intact WIM can still have hardware-specific dependencies.

The operation saves and hashes recovery files under System32 before disabling WinRE. The registry journal records the folder in WinREBackup. This local copy shares the system disk. The operation checks the staged WIM, deletes original Mint and creates a new recovery volume. It copies the payload and customization files and lets Windows generate the new registration. Before removing superseded recovery, it checks registration, hashes, protected boundaries and at least 300 MiB free. It checks again after C: grows. There is no automatic undo. The original GRUB option will no longer work.

The pilot still needs independent Windows testing of the entire relocation. A disposable NTFS volume test and a VM boot with simulated registration cannot establish this. Verify actual recovery startup, vendor diagnostics, Windows storage health, Mint persistence, and the ability to recover from an interrupted move on spare hardware. See [Microsoft's REAgentC reference](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/reagentc-command-line-options?view=windows-11) and [GPT recovery requirements](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/configure-uefigpt-based-hard-drive-partitions?view=windows-11).

## Failure handling

- The installed menu checks for the paired original Mint filesystem and GRUB configuration before showing its entry or visibility setting. Reusing partition 5 for WinRE or restoring menu defaults cannot restore a deleted installation. Use Windows Boot Manager if the migrated image fails after reclamation. Independently installed firmware entries and shared EFI files remain unchanged.

- If startup stops, record the displayed step. Allow the loader to finish cleanup. Use the original Windows Boot Manager or original Mint until the cause is understood.
- If staging was interrupted, inspect the app before rebooting. Retry rechecks identity and refuses changed EFI binaries. An incomplete folder can be set aside once without overwriting or deleting its data. A new attempt still requires enough free space.
- A stale active-session marker blocks further image boots and acceptance. Keep it and the image intact. Use independent offline checks of the host and inner filesystem. Do not force-mount NTFS or delete the marker to bypass the check.
- A stopped recovery operation can leave Windows recovery disabled or the original Mint partition gone. The last attempted step is stored under the local machine Unsplit migration registry key. Inspect the GPT, recovery registration and available recovery media before rebooting. The app blocks automatic retries. It does not automatically replay destructive steps.

## Build and verification

The installer builder checks the supplied pairing, then refreshes the reviewed legacy menu and pins the new EFI and preference hashes. The input kit stays unchanged. Unknown menu bodies fail the build. New installations and Restore Unsplit defaults use the last selected OS and five seconds. The one-time migration screen has its own timeout.

After reclamation, install the matching private update and use Migrate Mint → Update boot menu. The administrator commands `Unsplit.exe --check-menu-update` and `Unsplit.exe --update-menu` run the same inspection and update. The app requires the recognized predecessor, original paired kernel, healthy closed image, accepted firmware entry and no pending boot. It saves a verified copy in EFI/Unsplit, stages the new menu, replaces the active file and verifies the result. It preserves the live settings file, OS image and firmware order. Keep AC power connected. A power cut during an EFI filesystem write may require booting Windows Boot Manager directly.

Use trusted, reviewed seed files and geometry from the same machine. The builder extracts the private seed initramfs. Run it in an isolated Linux build environment. A checksum file supplied by a third party does not establish trust. Never publish a paired installer or include an old seed in a source archive.

```sh
python3 diagnostic/migration_kit.py PRIVATE_11M_DIR PRIVATE_GEOMETRY_JSON PRIVATE_KIT
python3 -IB installer/build.py PRIVATE_OUTPUT --migration-kit PRIVATE_KIT
python3 -IB installer/verify.py PRIVATE_OUTPUT --migration-kit PRIVATE_KIT
python3 -B verify_release.py
```

The paired-v2 loader checks the larger replacement boundary. For an existing installation, build with `--reuse-pair PREVIOUS_PRIVATE_KIT` on the kit generation command to retain its image identity. Verify the same original disk, image and seed. Use the prior installer to roll back only its boot files before changing versions, leaving hibernation off. Keep the verified Mint image. Install the new build, queue one boot, check the migrated desktop and shut down normally. Reopen the Windows review before accepting. Never mix loaders from different kits.

For the disposable KVM integration test, start in an empty working directory inside an isolated build container. Supply absolute paths to the repository and trusted 11M seed. The lab needs KVM, OVMF, QEMU, the systemd boot stub and ukify, cpio, zstd, binutils, GRUB tools, mtools, dosfstools, util-linux, e2fsprogs, ntfs-3g, systemd and mono-devel with the .NET Framework 4.7.2 reference assemblies. It constructs a synthetic seven-partition GPT, ext4 root with systemd and a smaller NTFS host. No physical device is attached to QEMU.

```sh
python3 "$REPO/diagnostic/migration_lab.py" "$SEED/EFI/Unsplit" run
```

The Windows C# file adapter and GRUB menu use fixture data in this test. The VM runs the actual copy, verification and shutdown code. The laboratory substitutes a smaller image, synthetic hardware identity, test RTC, automatic menu selection and a recovery stand-in. It cannot verify Windows firmware privileges, the ASUS firmware, real WinRE or the Mint desktop. The PowerShell test uses in-memory cmdlets on Linux. Actual Windows operations require separate qualification.
