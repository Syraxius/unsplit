# Unsplit release notes

## v0.1.0-alpha.32 · First public release candidate

- Build the native Windows installer and the patched EFI display modules from a pinned Debian environment.
- Check the Windows app lifecycle and bind release approval to the tested installer, source commit and asset checksums.
- Require a new ISO installation on Windows hardware alongside the existing signed Mint installation, plus a separate disposable boot rehearsal.
- Package the third-party sources, notices, inventory and GitHub build provenance alongside the installer.

## v0.1.0-alpha.31 · Existing Mint installations and button alignment

- Installed OSes detects completed, paired Mint installations even before a startup profile is imported. Manage startup accepts a profile for the selected installation only.
- Icon buttons center the symbol and label together on Windows, including Choose ISO. Navigation items retain a shared left edge.
- Boot menu and Secure Boot have separate pages and icons when Secure Boot is enabled.

## v0.1.0-alpha.30 · Windows app installation and removal

- Windows Installed apps now shows the Unsplit icon, publisher and version with a direct uninstall action.
- Running the matching setup again offers Repair and Uninstall. Both preserve Linux images, private profiles, boot files and firmware entries.
- Installer checks now verify the embedded icon, removal settings, product identity and Start menu cleanup.

## v0.1.0-alpha.29 · Signed startup in the Windows app

- ISO installation and partition migration now prepare a profile request when Secure Boot is active. The app can import [reviewed startup files](docs/BOOT-SAFETY.md#signed-startup), request local key approval and restore Windows first.
- Verified shutdown records on NTFS and EFI gate activation for new signed menus. A paired driver profile supports the existing ASUS Mint installation. New profiles let the distribution kernel load trusted drivers with signature enforcement enabled.
- Hibernation and Fast Startup can stay enabled for one-time switches from Windows. Eligible encrypted drives have an experimental TPM pairing path. Use a backed-up test PC.
- Disposable UEFI tests covered a signed Debian restart, two consecutive signed menu boots, refusal of an unapproved key and refusal of plaintext disks for encrypted profiles. Hardware and encrypted system-drive validation of the integrated app remain open.

## v0.1.0-alpha.28 · Protected boot qualification

- The separate [experimental Device Encryption path](docs/BOOT-SAFETY.md#experimental-device-encryption) lets the paired Mint kit use an existing recovery protector without a startup USB. The local installer asks for explicit consent. Windows Home system-drive boot remains untested.
- An isolated Windows 11 Enterprise guest completed four Mint desktop boots from encrypted C:, protector rotation, Windows recovery and removal of both test boot entries.
- The boot menu now clears for the selected OS. Linux can display its installed startup theme. The menu includes no per-OS splash images.
- Windows 11 Home encrypted a [disposable data disk](docs/BOOT-SAFETY.md#bitlocker-and-device-encryption). Signed Linux wrote to the nested ext4 image and Windows verified the return. Encrypted Windows system drives still need separate qualification.
- The [signed menu tests](docs/BOOT-SAFETY.md) completed four Windows and Debian round trips under virtual firmware with BitLocker and Secure Boot enabled. The protected menu now returns through firmware to avoid a BitLocker recovery prompt.
- The Windows installer flags known hibernation conflicts before boot preparation. Its native boot requirements remain unchanged.
- The [hardware inventory](qualification/README.md#windows-protected-boot-inventory) reports firmware Setup Mode and distinguishes the Fast Startup preference from the hibernation setting. A blocked update query no longer hides the rest of the report.

## v0.1.0-alpha.27 · Boot safety checks

- Added disposable tests for Secure Boot, measured startup and Windows hibernation signals.
- Documented the results and gaps for signed NVIDIA drivers and BitLocker. The [source package](docs/ALPHA.md) leaves all Windows installer requirements in place.

## v0.1.0-alpha.26 · Installer design review

- Aligned headings, fields and actions across Windows setup, Linux installation, migration and boot settings.
- Improved text wrapping, long-name handling and contrast. Confirmation dialogs now fit their contents.
- Updated the README with examples for games, AI models, video editing and multiple distributions.

## v0.1.0-alpha.25 · Windows release cleanup

- Kept boot preparation on the requirements screen and removed the duplicate trial prompt. Added animated confirmation on the restart and activation screens, with typed deletion available before activation.
- Retire matching temporary setup files only after verification and a confirmed one-time boot request. Original partitions and ISO files stay intact.
- Refreshed the shared-storage illustration and simplified the ISO review and Manage OS pages.
- Separated the native installer from the older Mint planner, partition reclamation and test commands. The Windows app no longer scans for legacy Mint images.
- Removed the live-image test setup from the native converter. Windows now shows short setup errors without passing through raw process output.
- Simplified startup and shutdown messages. Storage checks still run, with detailed output on failure and a local capacity report.
- Added checks against the extracted Windows app and boot payload to catch development features in a release build.

## v0.1.0-alpha.24 · Graphical boot menu

- The general installer now embeds the blue Unsplit menu, scaled fonts and Windows and Linux startup screens.
- The menu uses the firmware display mode, waits briefly for splash animation to settle and redraws after late firmware updates. Text mode remains available if graphics cannot start.
- Windows and the startup menu continue to share the default OS and countdown. A one-time Linux boot leaves the saved choice intact.

## v0.1.0-alpha.23 · Return to activation

- New ISO installations and migrations use sparse shared storage by default. Linux grows on first boot, then checks the 42 GiB Windows reserve on every boot.
- Setup installs the Windows management app. Getting started explains the ISO and migration paths.
- After a one-time Linux trial, Unsplit can resume at the next Windows sign-in. Activation still requires explicit approval and a verified clean shutdown.
- Windows and GRUB share the startup selection and countdown. Advanced options register, remove or open the Unsplit boot loader without deleting installed systems.
- Use this build with its matching native EFI files. It does not overwrite another loader or upgrade older EFI layouts in place.

## v0.1.0-alpha.22 · Native verification

- Get started offers a clean ISO installation or a copy of an offline ext4 root on the Windows disk. Neither path resizes partitions.
- Check prerequisites in context. Boot the selected OS natively once and activate it after a clean shutdown. Installed systems cannot be relaunched in Windows.
- Manage individual copies under Installed OSes. Hiding a boot entry keeps its data. Deletion requires typing the full name.
- Added a disposable Debian migration and boot test and a reproducible sequential I/O comparison. Windows hardware testing remains outstanding. Earlier native EFI layouts require separate review before upgrading.

## v0.1.0-alpha.21 · Unsplit

- Start with Choose ISO, then install, verify and activate. Find optional disk size and KVM settings in Advanced.
- Read the VM and native boot checklists separately. Unsplit asks before using temporary KVM access if Ubuntu denies permission.
- Calculate SHA-256 locally, check known filenames against the bundled catalog and display a copyable checksum for other files. Check the publisher’s own site before running unfamiliar media.
- The Windows app appears as Unsplit. The separate planning build uses the Unsplit Preview shortcut.

## v0.1.0-alpha.20 · Unsplit ISO

- Start with a trusted ISO and a publisher checksum. See space estimates at the point of disk selection.
- Open saved VMs from a list of private receipts. Older VMs remain accessible by folder name.
- Review optional native boot separately. Choose a single test, a persistent menu after verification or firmware entry removal. Cancel leaves the boot choice unchanged.
- The unsigned ISO build remains experimental. The public preview and paired Mint pilot are separate builds.

## v0.1.0-alpha.19 · Shutdown with busy sysfs

- Move the old sysfs mount into the shutdown environment after checking its type and removing its child mounts. Keep normal unmount and offline checks for Mint and Windows storage.
- Test a kernel device tree held open across shutdown and reject an unexpected filesystem in its place.

## v0.1.0-alpha.18 · Boot reports

- Recognize early kernel messages buffered until Mint starts its journal. Keep checking for time jumps and disk errors.
- Verify Windows-staged reports against their stored filesystem measurements. A missing original boot observation still prevents a full pass.
- Include the updated verifier when building a private upgrade from a fixed-size kit.
- Update a recognized shared-capacity pair with separate boot file backups and saved preferences.
- Retry busy unmounts briefly, check the image after automatic loop removal, and save the failed shutdown step when the verified host is still mounted.

## v0.1.0-alpha.17 · Shared space and Mint startup

- Run a verified Mint initramfs-tools device discovery stage with an already mounted root. Wait for detected display controllers before gpu-manager.
- Preserve sparse ranges when importing a previously exported Mint image.

## v0.1.0-alpha.16 · Paired installation management

- Grow the sparse image and ext4 on startup. Check the Windows budget on each boot and after reclamation.
- Add image detachment, exact-name removal, reattachment, and separate bootloader removal and restoration. Public setup remains a preview.

## v0.1.0-alpha.15 · Menu preferences and maintenance

- Remember the last Windows or Mint selection with a five-second countdown on fresh installs and after restoring defaults. Damaged preferences still require a manual choice.
- Supply a real background bitmap at every display size in legacy paired menus. Settings changes return directly to the graphical menu.
- Update a recognized menu after reclamation while keeping a verified backup, user preferences, Mint image and firmware order.

## v0.1.0-alpha.14 · Boot menu after reclamation

- Hide the original Mint GRUB entry and its visibility setting when the paired source or its GRUB configuration is gone. Check the source again on selection.
- Build the permanent menu from a verified private kit and check the exact embedded pairing. Preserve Windows, migrated Mint, firmware entries and saved preferences.

## v0.1.0-alpha.13 · Private WinRE hardware trial

- Record the OEM menu registration in Windows and on the recovery volume before relocation, after registration and after expansion.
- Allow DiskPart time to exit and recheck the recovery target before removing old WinRE.
- Add an opt-in first physical trial to the machine-paired installer. Public builds and ordinary private builds exclude that entry point.

## v0.1.0-alpha.12 · Partition order preview and recovery logs

- Explain why Linux space before Windows or behind intervening partitions cannot be reclaimed directly. The read-only planner identifies contiguous Linux partitions without selecting any additional partition for deletion.
- Preserve and verify the optional WinRE Reload.xml log after a recovery boot. Keep unsupported recovery content blocked. This update uses the same paired boot files as alpha.11.

## v0.1.0-alpha.11 · Recovery inspection and paired relocation pilot

- Check active Windows recovery and boot references during the paired migration review. Report protected configurations and the actual proposed C: gain.
- Preserve recognized vendor recovery files, check hashes and reserve at least 2 GiB for the replacement. Unknown recovery content blocks reclamation.
- Pair the Linux loader with the new boundaries. Existing private installations require a matching loader upgrade. Physical recovery relocation remains unqualified.

## v0.1.0-alpha.10 · One-time migration screen

- The first restart previews the source and destination, then begins copying after 15 seconds. Choose Start copy now or Restart. Moving the selection cancels the timer.
- The permanent menu is offered only after the copy has been verified. A one-time firmware entry cannot replace an unrelated or persistent boot entry.

## v0.1.0-alpha.9 · EFI partition verification

- Match the mounted system volume by its volume GUID path, GPT partition identity, system role and EFI partition type. Windows can leave the partition drive letter empty during a temporary EFI mount.

## v0.1.0-alpha.8 · Windows migration compatibility

- Compile against the .NET Framework 4.7.2 API and parse the private manifest with Windows-compatible string overloads. This fixes a missing-method error before migration staging on Windows 11.

## v0.1.0-alpha.7 · Paired migration development build

- The private Windows installer stages Unsplit on a single paired PC. It supports one-time migration, verification, repeat boots, acceptance and rollback.
- The disposable UEFI test uses the Windows file adapter and GRUB to exercise the offline loader, including persistence after synthetic NTFS growth.
- Recovery relocation has a separate review and confirmation flow. The Windows actions have only run against simulated storage. Physical qualification remains open.
- Public builds omit all private firmware and disk pairing resources.

## v0.1.0-alpha.6 · Windows repair

- Fixes Windows Installer error 1603 on repeat repair. Setup now keeps the embedded MSI filename stable across separate temporary folders. The Windows test covers both an intact install and a missing application.
- Includes the application file version in the MSI so upgrades install the executable and its shortcut.
- Copies a full synthetic ext4 image into NTFS and verifies it before and after simulated partition reclamation. Checks a layout with a gap before the OEM partitions. All writes in this test target newly created regular files.
- Physical migration, Windows Recovery relocation and partition reclamation remain unsupported.

## v0.1.0-alpha.5 · Windows preview

- Replaces the two-package preview with one Windows x64 setup executable. The app uses local Windows storage APIs. No Linux installer or report handoff is needed.
- Adds a storage overview, preliminary ext4 migration estimates, a Mint ISO downloader and verifier, and inspection and export for idle Mint trial images.
- Checks the MSI inside Setup, exercises the UI and verifies estimates against two ext4 fixtures. A hosted Windows job covers the native lifecycle.
- Boots a verified Linux Mint 22.3 Cinnamon ISO directly from NTFS on a disposable virtual disk. See the [live boot test](docs/RELEASE.md#optional-mint-live-boot).
- Leaves OS installation, boot changes and physical migration outside the public app. Read the [preview notes](docs/ALPHA.md).


## v0.1.0-alpha.4 · space planner preview

- Adds a Windows x64 MSI for the report collector and a Linux DEB for space estimates. Both have offline examples. See the [installation guide](installer/README.md).
- Includes an optional QEMU demo of the GRUB menu on Linux with simulated boot destinations.
- Documents the [single-machine Mint trial](diagnostic/results.txt), the [equivalence checks](docs/EQUIVALENCE.md) and the limits of that evidence.
- Adds cross-platform report tests, package verification and a Windows installer lifecycle check for CI.

The public apps cannot migrate an OS or reclaim partitions. See the [prerelease notes](docs/ALPHA.md) for limitations.

## v0.1.0-alpha.3 · local source preview

- Adds the [read-only planner and disposable VM manager](docs/MANAGER.md), a PowerShell preflight and a synthetic GPT backup, extension and restore exercise.
- Repeats the encrypted desktop handoff across 11 checked sessions with two successful Windows verifications of both sparse files. A one-time packing step and larger trim granularity follow an earlier Windows error 665. Long-term fragmentation remains unqualified.
- Combines Windows, TPM unlock, a synthetic Mint migration and Ubuntu in the [encrypted desktop lab](research/bridge/README.md). See [verification and failures](research/bridge/results.txt) before interpreting results.
- Exercises in-place reservations, a protected reserve, a separate emergency allocation and refusal of incomplete allocations.
- Verifies two Windows-only lab boots with a corrected removal helper, then restores the previously verified VM selection. This staged retest still needs independent reproduction.
- Adds a conditional Lean migration model, 512 implementation comparisons, 1,000 synthetic writer exits, a file benchmark and a reviewer checklist.

Physical installation, existing-disk migration, WinRE relocation and the daily laptop trial remain blocked.

## v0.1.0-alpha.2 · local source preview

- Integrates the conventional Windows layout, two Linux roots and measured BitLocker boot lab. Includes a shared-capacity experiment and two complete VM run summaries.
- Adds a signed Ubuntu desktop lab and a Linux-only pressure test with the shared reservation function.
- Adds a Lean handoff model, checkpoint staging recovery and 1,000 seeded interruptions of a synthetic checkpoint writer.
- Adds the independent qualification kit, project policies, CI definition, source allowlist and byte-for-byte local rebuild test.

This is an experimental snapshot. Physical installation and migration remain unsupported. The original filter-based VM commands are retained for reproduction.

## v0.1.0-alpha.1

First source preview by [@syraxius](https://github.com/syraxius), distributed under the [MIT license](LICENSE).

The [installer](windows/INSTALL.md) creates a disposable QEMU/KVM workspace on Linux. Windows 11 uses NTFS and Alpine runs from an ext4 image inside it. Either system can reuse space released by the other without changing partition boundaries. The available counts can differ across boots.

### Recovery and removal

- Each boot works on its own disk and TPM copy. After a clean shutdown and filesystem checks, the host publishes a checkpoint and retains one previous checkpoint.
- `recover` discards interrupted work. **A crash loses the entire unfinished session, including files saved in the guest.** The host must have room for the copies.
- `remove-linux` deletes the Linux image and reserve in a working copy, restores the Windows EFI fallback loader and tests a Windows boot. Use `rollback` before the next successful session to undo removal. Windows still uses the experimental disk filter.

### Evidence and scope

The [first boot and capacity tests](windows/native/results.txt) cover space reuse, low-space refusal and reclamation. The [recovery and installer tests](windows/managed-results.txt) cover three forced guest exits, filesystem checks, removal and rollback. Run `./check.sh --lean` for the source tests and three Lean models.

Use disposable VMs only. Windows runs in Audit Mode with a test-signed driver and Secure Boot disabled. The installer needs separately obtained OS media and build tools. Physical installation, host power-loss recovery, production signing, anti-cheat compatibility and native performance are open work.

To build the source ZIP and its SHA-256 file, run `python3 -B release.py` from a clean checkout with an empty `dist/` directory. The packager uses an explicit list of source files and refuses to overwrite existing output.
