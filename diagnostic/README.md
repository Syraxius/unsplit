# Unsplit boot trials

**Research record for one development laptop.** The [11M results](results.txt)
cover a persistent Mint boot from NTFS, the direct hibernation check
and a clean offline check after restart. Original Mint remains the default.
The 11k display handoff avoided a firmware animation redraw on this machine.
The cause of the earlier STOP 09 is unknown.
If it recurs, photograph the step and exit code, let shutdown finish and
return to original Mint. Leave any new marker in place for inspection.

Private first-boot experiment for the designated ASUS GU604VI. The EFI file is unsigned and intended for the machine's existing Secure Boot off configuration. Keep Secure Boot, Setup Mode, firmware keys and the internal boot order unchanged. If the machine's settings have changed, stop.

## Standalone GRUB trial 11

**Private candidate for the GU604VI. No installation is performed by the builder.**
The trial 09 GRUB hook is optional. The base bundle contains three
files for a new `EFI/Unsplit` directory on the paired EFI system partition.

| File | Purpose |
| --- | --- |
| `unsplitx64.efi` | Standalone x86-64 GRUB, embedded menu, theme, expected ESP identifiers and Mint loader checksum |
| `mint-09.efi` | Byte-for-byte copy of the paired trial 09 loader, with its original safety checks |
| `settings.env` | Private 1 KiB GRUB environment block, initially set to wait for input |

The original build showed part of the ROG logo over the menu on the GU604VI.
Trial 11b clears the console before initializing graphics, waits up to two
seconds for the firmware splash to settle and clears the screen before
rendering the theme. Its installer-free bundle has the same names. For the
side-by-side laptop test only the new manager was added as `unsplit11b.efi`.
It shares the existing Mint payload and preferences. Keep the original
`unsplitx64.efi` in place. The physical trials use one-time firmware
selections. Choosing Restart returns to the normal boot order.

Trial 11c keeps the 11b splash workaround and makes GRUB's terminal
cover the screen when starting an operating system. This avoids leaving
the menu visible around a black terminal window. The display can still
go completely black as the kernel takes over. Compare the graphical
preview's `handoff.png` against `menu.png` and check for remaining menu
pixels around the edges. The GU604VI has the 11c manager alongside the
other builds as `unsplit11c.efi`. All three use the same settings and
Mint loader. A one-time boot does not change the preferred firmware entry.

Trial 11d drops the top-left startup captions. Trial 11e embeds a centered
Unsplit mark and the selected OS name for the two direct graphical paths.
GRUB paints it after loading the EFI application. No timer holds the image
on screen. Firmware and the OS can replace it immediately. Serial and text
output still clear the screen without artwork. Loader error messages remain.

The GU604VI has `EFI/Unsplit/unsplit11e.efi` and `unsplit11f.efi` alongside
11c. Tests use BootNext only. The permanent Ubuntu path opens original Mint's
own GRUB configuration. The trial 09 three-item menu is retired. The
instructions for that older menu below describe the prior installation.

Trial 11f removed the two-second wait before the first graphical menu.
The ROG rectangle returned on the ASUS and cleared on a selection change.
Keep 11e available and the Ubuntu firmware entry first in the boot order.

Trial 11g uses the 11e wait and a separate pair of files. Its manager,
`EFI/Unsplit/unsplit11g.efi`, checks the digest of `mint-09b.efi` and
launches it from the same directory. Managers from 11g onward use the
detailed shutdown messages. 11g uses unmodified GRUB. For the
test, keep AC connected, select **Linux Mint 22.3 Zena (Unsplit)** and
use a normal restart from the login screen. The next boot should follow
the permanent Ubuntu entry back to original Mint.

### GU604VI display experiments

11h and 11i keep the 09b payload and show the menu immediately. Their
private GRUB builds repaint the top-level graphical menu for up to 2.5
seconds while it is idle. 11h repaints the menu after 60 ms of idle time
between draws. 11i uses the existing EFI GOP shadow buffer for an unchanged
selection and waits 2 ms between copies initially, then 8 ms. The actual
frame interval also depends on GRUB polling and firmware speed. Neither
build prevents the firmware from drawing. The earlier stock path is
available in 11g. Keep the patched GRUB sources and build instructions
with the private lab artifacts. The normal builder uses system GRUB.

11j adds automatic display sizing. The private build uses `keep_mode=True`
and supplies its module directory through `repaint_modules`. It loads EFI GOP
without the native PCI adapters. With `gfxmode=auto`, the GRUB 2.12 GOP
driver prefers the active firmware mode where available. The instrumented
graphics terminal publishes its actual width and height to two temporary
GRUB variables. These select a bitmap font size, row height and spacing.
The menu stays in the same mode as the firmware when that mode is usable.
The text console remains available if graphics initialization fails.
This experiment does not change the firmware splash setting.

11k opts into `settle=True` with the private native-mode build. Its EFI GOP
driver includes `grub11/settle.h` before drawing the first menu. It checks
the ACPI BGRT position and bitmap dimensions, then samples the live pixels
there about every 33 ms. Missing or unusable metadata selects a centered
region. Neither path stores the pixels on disk. After 300 ms of unchanged
RGB values the menu replaces the splash. A uniformly dark border supplies
the background color. Otherwise the regular theme applies.

A pending key ends the wait and remains available for menu navigation.
There is a 2.5 s polling limit and a fallback on read or allocation failure.
The limit cannot interrupt a stalled firmware call. The experiment can miss
changes outside the sample, pauses in the animation or later firmware
draws. The short repaint period from 11j remains enabled. In the GRUB
console, `echo $us_splash_result $us_splash_ms $us_splash_region $us_splash_bg`
reports the decision, elapsed time, sample location and optional color for
this boot. The normal build has no observer.

The external HDMI connector on this machine is on NVIDIA. Check it at
LightDM before signing in. Cinnamon can apply its own working configuration
even when the greeter showed only the internal panel. In both affected
boots, gpu-manager checked PCI drivers before Intel and NVIDIA had bound,
and the PRIME setup script skipped activation. The trial file
`gu604vi/90-unsplit-gpu-wait.conf` is specific to these two PCI addresses.
It runs before Mint's normal GPU detection and continues on timeout.
No refresh rate or display layout is forced.

The only login-screen change is the copy at
`/etc/systemd/system/gpu-manager.service.d/90-unsplit-gpu-wait.conf`
in migrated Mint. To roll back, remove just that matching file from the
running migrated system and restart normally. Do not restart LightDM in
an active desktop session. The original installation needs no changes.

Windows starts the existing Microsoft loader on the same ESP. Mint (Unsplit)
boots the writable 128 GiB copy on Windows. Original GRUB opens partition 5's
distribution configuration with the embedded GRUB modules and bypasses the
trial 09 menu hook. Compatibility with all distribution scripts and modules
is unverified. The Original GRUB entry and its setting require the paired
filesystem UUID and a readable GRUB configuration on partition 5. The menu
checks again when selected. Standalone trials require the original seven
partitions. Only a paired migration build with a matching final layout can
boot the migrated image after reclamation. The independent Ubuntu firmware
entry then ceases to be a fallback for the removed installation.

Use arrows and Enter to select and Esc to go back. The highlighted item in a
settings submenu is the saved value. Changes apply on the next startup.
New menus remember the last selection and wait five seconds. With no history,
Windows is the default. Turn off Remember last selection to use a fixed OS.
Select Boot timeout → Wait for my choice to stop automatic startup. Five,
ten and thirty seconds are available. Remembering a selection takes priority over
the default OS. It records a successful chainloader load before OS startup,
so a failed OS boot may be selected again. Device, firmware and original GRUB
choices never replace the remembered OS. Damaged or missing preferences
fall back to a manual choice. The repeated settings fields detect inconsistent
values and provide no protection against deliberate changes. Compare the
initial manifest before first boot. The settings digest can change afterwards.

Other devices are discovered on demand by checking firmware-visible FAT
volumes on other disks for the standard x86-64 removable EFI path. Select
the device and then choose to boot it once. Only use trusted media. The
manager is unsigned and does not authenticate external media. Use the ASUS
boot menu for other devices or network boot. Firmware setup appears only
when GRUB reports support.

### Building and testing in an isolated Linux environment

Use Python 3.11+, GRUB x86-64 EFI tools, DejaVu fonts, rsvg-convert
(librsvg2-bin on Debian), QEMU/KVM, OVMF, sfdisk,
dosfstools, mtools and e2fsprogs. Run from the project root. Keep all machine
identifiers, the trial handoff, resulting files and settings private.

```sh
python3 -m unittest discover -s tests -p 'test_standalone.py'
python3 diagnostic/standalone_lab.py
python3 diagnostic/standalone.py "$trial09" "$fresh_output" \
  --loader-sha256 "$verified_digest" --esp-partuuid "$verified_esp_guid"
python3 diagnostic/standalone_lab.py --preview "$fresh_output" --trial "$trial09" \
  --loader-sha256 "$verified_digest" --esp-partuuid "$verified_esp_guid"
```

The serial lab uses synthetic files. Its Windows and Mint stubs record
handoffs. The original GRUB fixture exercises the distribution menu both
with and without the trial 09 hook. The preview boots the
actual candidate in QEMU with a synthetic ESP carrying the paired IDs.
It cannot establish that Windows or the migrated system starts on hardware.

Before a physical trial, confirm the switch and restart with the owner.
Recheck AC, disk identity, free space, firmware and Windows state. Stage only
into a new directory, verify readback, retain the independent Windows and
Ubuntu entries and test a one-time boot before changing the default.
Do not replace the Microsoft, Ubuntu or fallback EFI executables. Do not
change firmware keys, delete partitions or reclaim space.

## Internal persistent trial 09

**[Windows check 10](results.txt)** initially reported a volume bitmap discrepancy. A follow-up Windows scan found no problems. The cause of the first report remains unknown. The installed loader cannot detect this finding from the dirty bit alone. Pause writable trials if the warning recurs.

**This experimental entry writes directly to the existing Mint image on C.** There is no independent backup. Damage to NTFS could affect both Windows and the copy. The internal loader and GRUB entry live on original Mint. Keep that partition, its boot files and the original boot order in place. The SanDisk is optional for this trial.

The installed Mint shim and GRUB remain the firmware's Linux path. GRUB sources a small hook after reading its standard configuration. The hook opens a separate menu that waits for a selection. The Windows Boot Manager firmware entry still works independently.

| First menu | Action |
| --- | --- |
| Windows | Start the existing Microsoft EFI loader directly. |
| Linux | Start the compact Unsplit loader from original Mint and use the migrated image on C with persistent writes. |
| Linux (GRUB) | Open the full distribution menu for original Mint, including its normal boot, advanced options and custom entries. |

1. From original Mint, remove the SanDisk and restart on AC via the usual Ubuntu firmware entry. Choose **Linux** to start the writable trial. The first menu does not change the saved GRUB entry.
2. Leave AC connected for the offline checks. If you see `STOP 09`, take a photo, allow cleanup and start original Mint. After any unclean exit, inspect storage offline before booting Windows or retrying. Do not delete the `active09` marker to bypass the check.
3. Sign in. Check `cat /run/unsplit-trial` and `findmnt -no SOURCE,FSTYPE,OPTIONS /`. Expect trial 09 and a writable ext4 loop root. The earlier overlay session was temporary. Trial 09 changes persist, including any edits to files and settings. Avoid upgrades, sleep and hibernation during this experiment. The loader pins a single kernel.
4. Use a normal restart or power-off. Keep power connected while the shutdown hook unmounts Mint, checks ext4, detaches the loop, clears the active marker, flushes and unmounts Windows storage and probes NTFS. A second boot or offline readback is needed to verify persistence on the physical machine.

The three additions on original Mint are `/boot/unsplit-09.efi`, `/boot/grub/custom.cfg` and `/boot/grub/unsplit-menu.cfg`. This laptop had no previous custom configuration. A flag passed to the distribution menu prevents the hook from reopening the first menu. For rollback, choose **Linux (GRUB)** and then the regular Mint entry. Only retire these additions after matching all three to the private build checksums. Leave the existing GRUB, EFI and Windows files intact.

### Shutdown diagnostics

To rebuild the private 11g candidate from a trusted trial 09 bundle, run
`python3 diagnostic/repack_shutdown.py "$trial09" "$fresh_output" --loader-sha256 "$verified_digest" --esp-partuuid "$verified_esp_guid"`
in the isolated build environment with objcopy, cpio, zstd, ukify and the
systemd EFI stub. The builder checks the kernel and startup script and
compares the unpacked result with the source tree after replacing the
shutdown hook. For the private installation only the two EFI binaries
were added, renaming the generated manager to `unsplit11g.efi`. The
existing preferences file was retained.

The local shutdown hook now reports the failing step and exit code on
the console. Photograph the stop message and let the machine power off.
The active marker is normally removed after ext4 checks, loop detach and
sync. A later failure can still leave the Windows volume unverified even
when the marker is absent. A stop always calls for offline inspection.

In an isolated Linux lab run
`python3 diagnostic/shutdown_lab.py /path/to/kernel /path/to/unpacked-initrd`
with the pinned trial 09 kernel and a trusted unpacked trial 09 initrd.
Use QEMU/KVM, cpio, sfdisk and ntfs-3g. The test copies only the runtime,
module list and modules. It creates its own disposable disk, synthetic
profile and init script. Two clean cases and eight injected failures
check the console result and marker state after guest power-off.

### Retiring the three-item menu

Start original Mint on partition 5. The migrated system intentionally
protects other partitions and disables EFI runtime services. Verify the
independent manager, its separate Mint loader on the ESP and the firmware
entries first. Check the distribution's `grub.cfg` syntax and confirm that
it only sources `custom.cfg` when present. Archive the three verified additions
outside their active paths on the same filesystem, moving `custom.cfg` first.
For rollback restore it last. Never move a modified or pre-existing custom
configuration. No GRUB regeneration or partition changes are needed.
The Ubuntu firmware path then follows Mint's own GRUB settings. Making a
standalone manager the persistent default is a separate firmware change.
On the GU604VI the verified archive is `/boot/.unsplit-09-retired/` on
original Mint, with the same relative paths as under `/boot/`. It shares
the original disk and offers no protection against disk failure. Check for
new files at the old paths before restoring. Never overwrite user changes.

The intended independent design uses the existing EFI system partition with a dedicated Unsplit directory, a selectable firmware entry, and tested current and fallback boot files. Both Linux paths should be able to start the migrated image without partition 5. The GRUB path needs an image-aware kernel menu and an update mechanism. Neither requirement has been qualified on this laptop.

The first boot verifies the same paired GPT layout, clean Windows state, completion marker, pinned image UUID and kernel as the lab profile expects. It requires enough free space to fill the remaining holes in the 128 GiB image and leave 42 GiB for Windows and overhead. The shutdown marker is an interruption detector. It cannot make two layered filesystems atomic or prove Windows will accept a fragmented sparse file. Keep hibernation and Fast Startup off.

### Automatic migration checks in newly built 08 and 09 loaders

Use a trusted full checkout when collecting a new private kit on original Mint. Wait at least two minutes at the login screen and keep the intended devices attached. For an already paired diagnostic USB, the collector takes the SHA-256 of its pairing file and emits a private tar stream. Save it on separate private storage.

```sh
umask 077
sudo python3 -IB diagnostic/trial_collect.py "$pair_sha256" > "$private/kit.tar"
```

The collector records an original boot observation in `target.json`. The fresh-copy builder requires this observation and the pinned Mint kernel. Older kits can still produce reuse-only or persistent loaders. Build on trusted x86-64 Linux with a C compiler, static glibc development files and Python 3.12. The fresh-copy loader includes its own offline Python runtime. Check the resulting EFI file size against the destination before staging it.

Before any writable Windows mount, trial 08 checks the observation against the source volume. After the rsync checksum pass it measures both offline trees and compares them. A successful run saves `evidence.json` next to `mint.ext4`, flushes and reads back the record, then writes `complete`. A failure can leave a partial copy. A retry refuses to overwrite that directory. Keep these unsigned records private and treat the USB and Windows administrator as trusted.

Trial 09 copies the record into private RAM while Windows is read-only. A temporary timer invokes the observer with Mint's Python after 125 seconds. See [reading the result](../docs/EQUIVALENCE.md) for commands and limitations. A copy that predates these measurements can still boot. The observer reports incomplete evidence or findings requiring review. It never authorizes reclaim.

### Checking for Windows hibernation without listing the root

New 08 and 09 builds check for `hiberfil.sys` directly after each NTFS mount. The helper checks all 2,048 ASCII case combinations on the existing case-sensitive mount. It refuses any matching entry, including a dangling link, and stops on lookup errors other than a missing name. The other checks for unsafe Windows state still apply. Absence of this file alone cannot establish a clean shutdown.

Listing the whole Windows root can cause [NTFS3 to load unrelated reparse points](https://github.com/gregkh/linux/blob/v7.0.14/fs/ntfs3/dir.c#L302-L325). On the GU604VI the two warnings identified the same Windows compatibility junction. NTFS3 [prints record numbers in hexadecimal](https://github.com/gregkh/linux/blob/v7.0.14/fs/ntfs3/super.c#L148-L149). For example, `ino=9300` identifies decimal record 37632. See the [11M investigation](results.txt) for the evidence. The observer still reports link-count warnings. Investigate any recurrence independently, especially if a different record is involved.

### Inheriting Mint's hardware clock policy

The writable paths need a system clock before Mint starts. New builds read the [Mint systemd clock policy](https://github.com/systemd/systemd/blob/v255/src/shared/clock-util.c#L50-L110) from the selected read-only ext4 root on each boot. A fresh 08 migration uses the original installation before checking the Windows approval age. Persistent 09 uses the migrated installation before opening Windows for writes. A read-only repeat of 08 lets Mint initialize the clock itself.

- With `UTC` or no mode in `/etc/adjtime`, the loader leaves the kernel clock alone. The desktop timezone can be anywhere.
- With `LOCAL`, the helper resolves `/etc/localtime` inside that root. It uses the installed zone rules at the raw startup time, including seasonal and fractional-hour offsets. It requests the [Linux one-time adjustment](https://github.com/torvalds/linux/blob/v6.12/kernel/time/time.c#L158-L185) and verifies the shift against elapsed boot time. [Mint's subsequent systemd call](https://github.com/systemd/systemd/blob/v255/src/core/main.c#L1440-L1453) cannot apply the shift twice.
- An unknown mode, a missing zone file in local mode, a truncated zone data block or an unexpected adjustment stops the writable path before writes. The loader reads configuration files only and never runs a program from that root to set time.

The helper never opens an RTC device or edits either operating system's timezone settings. The loader follows Mint even when the physical clock disagrees with Mint's configured zone. For example, an RTC set to UTC+8 and Mint configured for local time in Jakarta produce a system clock one hour ahead until synchronized. Windows approval still requires a valid timestamp. Accurate offline time requires a consistent RTC and OS configuration. Ambiguous local times during daylight-saving transitions have the same limitations as Mint's own startup logic.

The paired 08 and 09 boot files need a full rebuild to pick up this code. A later timezone change in the installation requires no rebuild. Earlier standalone scratch diagnostics have their own time handling.

### Comparing container failures

Before migration, record which containers already fail to start. Docker can report an active service even when individual containers fail. For a missing bind source, compare the container ID, source path and error with a boot from the original root UUID. Check whether the path exists on each side and whether a separate filesystem normally supplies it. Keep personal paths and IDs out of shared reports. Investigate any source that exists only on the original before proceeding. Creating an empty directory can hide missing data.

### Internal boot lab

Run `python3 diagnostic/internal_lab.py` with the trial 08 kit and systemd test tree. Include Mint's systemctl, systemd-shutdown, their libraries and the shutdown, reboot, poweroff, umount and final units. The optional `mint-grub/` directory should contain the installed shimx64.efi and grubx64.efi. Otherwise the lab builds standalone GRUB. The lab uses synthetic files only. After the 08 copy it removes USB from the virtual hardware. It sends keys to select each first-menu option, chooses an advanced entry in the original menu, and runs an EFI test application at the Windows loader path. It also chainloads the 09 image, exercises reboot and power-off, and verifies a UID 1000 checksum across boots. Refused boots require full disk hash equality.

For the scheduled comparison, include Python 3 with its standard library, systemd timers, D-Bus, journald, journalctl, timedatectl with a working timedated service, findmnt and lsblk. The lab advances the timer to seven seconds. QEMU supplies a UTC+8 RTC and no network. The first persistent boot changes the synthetic copy's zone from Singapore to Jakarta. The second boot must pick up the new offset without a loader rebuild. A read-only 08 boot then checks the same case with systemd alone. The timer result should be `REVIEW REQUIRED` with a synthetic baseline and no NTP. A fixture without Python exercises storage and startup time only.

Install the lab host's zoneinfo database. Run `python3 diagnostic/clock_lab.py` with the systemd fixture to compare winter and summer boots in New York and verify refusal when local timezone data is missing. The ordinary 08 suite uses a UTC RTC with a Kathmandu display zone. The clock unit tests compile a policy reader without the system clock setter.

For the junction regression, install the ntfs-3g development headers and library in the disposable lab. Run both suites with the synthetic fixture enabled.

```sh
UNSPLIT_TEST_JUNCTION=1 python3 diagnostic/trial_lab.py
UNSPLIT_TEST_JUNCTION=1 python3 diagnostic/internal_lab.py
```

The fixture creates a junction in the freshly formatted 512 MiB test file with a long name, a DOS alias and a stored link count of one. Both labs capture kernel warnings over serial and fail on an NTFS3 link-count correction. Only lab builds increase the console log level.

## Mint copy trial 08

**The paired SanDisk now starts the existing copy only.** Leave AC and USB connected, restart and select the UEFI SanDisk once with Esc. Skip Windows preparation. After signing in, check that `cat /run/unsplit-trial` identifies trial 08 and `findmnt -no FSTYPE /` prints `overlay`. All session changes disappear at shutdown. To return, shut down, remove the USB and start the original Mint. On a stop, photograph the screen and allow shutdown to finish.

The replacement loader protects the NVMe disk before opening Windows. It requires the original copy's completion marker and runs a read-only filesystem check. A missing or partial image stops the boot even with a valid Windows approval. The old USB files are archived in `CHECK08`, with the previous launcher renamed to `PREP08.saved`.

### Original copy procedure

**Private experiment outside the source preview.** The original trial 08 loader writes to the internal Windows volume. The owner accepts the risk of damage to Windows without a separate backup for this trial. The copy includes personal files and keys on unencrypted NTFS. The original Mint partition offers a boot fallback and cannot restore Windows.

1. Connect AC and boot Windows normally. On the paired USB, run `PREP08.cmd` as administrator. Press Y at “Arm the USB and disable hibernation” to proceed. This checks Windows and the USB, requires at least 168 GiB free, disables hibernation if necessary and creates `ARM08.TXT` on the USB. Windows hibernation and Fast Startup stay unavailable until explicitly restored. If abandoning the trial, remove the USB and use `powercfg.exe /hibernate on` from an elevated Windows terminal to restore hibernation.
2. Only after `READY 08`, save work and run `shutdown.exe /s /t 0`. Within 24 hours use the one-time UEFI menu to boot the SanDisk. There is no further prompt before writing. Keep power and USB connected. On a stop, photograph the message and let cleanup finish. Leave partial copies alone.
3. The USB checks the offline source and destination before copying Mint into a new 128 GiB sparse `mint.ext4` under a unique Unsplit directory on C, budgeting 40 GiB for Windows. It checks the copy against the original, reopens storage read-only and starts Mint with a temporary RAM overlay. Verify with `cat /run/unsplit-trial`. Session changes disappear on shutdown. A later USB boot reuses the completed copy.
4. Shut down, remove the USB and start the original Mint or Windows normally. Leave the partition layout, internal EFI files, recovery environment and OEM partitions intact. This exercise does not qualify persistent desktop writes or partition reclamation.

### Repeat boot regression test

Run `python3 diagnostic/trial_lab.py` from a lab directory containing the pinned kernel and tools in `kit/`. QEMU uses synthetic NVMe and USB files. A UID 1000 process must read the mount table through `/etc/mtab` while the backing mounts remain private. The test also replaces the loader, checks an existing boot and removes the synthetic image to test refusal. Each repeat or refused boot must leave both disk hashes unchanged.

For the system bus check, provide a `systemd-test/` tree with Mint's systemd, systemd-executor, dbus-daemon, dbus-send, their libraries, dbus.service, dbus.socket and the stock system bus configuration at their installed paths. The fixture supplies synthetic accounts and requires a successful D-Bus query as UID 1000. Keep this tree and all private boot media out of the repository.

## Earlier checks 01 through 07

**[Check 06](#shared-space-test-06) takes one boot.** On a prepared SanDisk, skip preparation and follow the check 06 steps below. Checks 01 and 02 also take one boot. Checks 03 through 05 use two boots and a disposable image on the paired USB. Follow the procedure for [check 03](#usb-persistence-check-03), [check 04](#alpine-usb-boot-04) or [check 05](#ubuntu-desktop-test-05) shown on the screen.

## Prepare the USB

1. Stay in Mint. Connect AC power and use a dedicated FAT32 USB stick with at least 32 MiB free for 01 or 02. Checks 03 and 04 each require the designated SanDisk and at least 320 MiB free. Each of checks 05 and 06 uses the same stick with at least 600 MiB free. If the drive identity or contents are uncertain, stop. No formatting, raw disk imaging or partition changes are needed.
2. Extract the private ZIP onto that USB. Check that `EFI/BOOT/BOOTX64.EFI` and `SHA256SUMS` are directly under the USB root. Never overwrite an existing EFI folder or copy the files onto the internal EFI partition.
3. Safely eject, reconnect and read back the copy. In a terminal at the USB root, run `sha256sum -c SHA256SUMS`. Check the EFI file against the independent build record in `diagnostic/results.txt` too. On Windows use `Get-FileHash -Algorithm SHA256 'X:\EFI\BOOT\BOOTX64.EFI'` with the verified USB letter in place of X. Stop on a mismatch.
4. If Windows encryption is enabled or unknown, have the [BitLocker recovery key](https://support.microsoft.com/en-us/windows/find-your-bitlocker-recovery-key-6b71ad27-0b89-ea08-f143-056f5ab347d6) available privately on another device or on paper before booting. Never send a key or a photograph of a recovery screen.

## When ready to boot locally

1. Save work and shut down Mint completely. Stay by the laptop with a camera. The diagnostic has no network access or SSH.
2. With the verified USB connected, hold Esc and press Power. Release Esc when the [ASUS boot menu](https://www.asus.com/us/support/faq/1013017/) appears. Select the UEFI USB entry once. If it is absent, ambiguous or blocked, stop. Leave firmware settings alone.
3. Photograph only the Unsplit results. The program displays them for 60 seconds and requests power-off. If another OS opens, shut it down normally. If the screen stays blank or shutdown fails, record what happened and stop before retrying.
4. After power-off remove the USB and start Mint normally. Record whether the original boot still works. A failed return, any CHECK or any unexpected behavior stops the trial. Verify the original Windows boot separately before any migration work.

## Reading the result for check 01

PASS means this kernel started via UEFI, recognized the model or QEMU, loaded the requested modules, found NTFS3, ext4 and loop support, and saw one NVMe namespace with partitions numbered 1 through 7. CHECK means at least one expectation failed.

The kernel reads partition information. The RAM-based program mounts only read-only sysfs and procfs. It has no block device nodes, disk mounting step, swap activation, unlock, repair or installer. Firmware can still record a boot. The check cannot establish disk identity, partition contents, filesystem health, BitLocker status, Windows bootability or migration safety.

## Storage check 02

The second USB image follows the same one-time boot and photo procedure. It displays **RAM STORAGE CHECK / 02**. The image includes just the NTFS3 module, two blank filesystems and two loop device nodes. It excludes the NVMe and VMD modules. Before writing scratch data, it checks for unexpected block devices and stops on detection.

The test creates a sparse 160 MiB ext4 image inside 256 MiB of temporary NTFS. It writes 32 MiB, closes both filesystems, reopens them, compares every byte, deletes the sample and issues TRIM. A final read-only remount checks markers and deletion. The screen shows available NTFS space in KiB before writing, after writing and after trimming. PASS requires a decrease of at least 32 MiB and a return of at least 31 MiB. The 1 MiB tolerance allows for filesystem metadata. A successful TRIM call alone cannot pass.

All test contents disappear at power-off. The test cannot qualify a Windows system volume, persistent recovery, performance or migration. Keep both USB builds private. Template UUIDs and creation times can vary. Verify the specific build used.

### Optional comparison under the installed Mint kernel

On the designated development system, use `bash diagnostic/ram-check` from a trusted checkout. It takes no paths. The systemd service uses a private mount namespace, read-only system paths, a block device policy limited to loop devices, and a 320 MiB tmpfs with swapping disabled. It needs sudo, 2 GiB of available RAM, Python 3.12, util-linux, ntfs-3g, e2fsprogs and systemd. This test formats only newly created regular files. A warning from mkntfs about a regular file is expected.

The comparison uses ntfs-3g when the installed [Mint configuration](https://github.com/orgs/linuxmint/discussions/680) blocks NTFS3 autoloading. It leaves the configuration untouched. A failure to return space is a failed test even when all checksums match. See the [observations](results.txt) before interpreting the result.

## USB persistence check 03

This build targets the dedicated SanDisk test stick on the GU604VI. It includes USB storage, filesystem and loop support. It excludes NVMe and VMD modules. It checks the machine, removable device, partition layout and pairing markers before attempting to mount the USB for writing. The markers prevent accidental mix-ups and provide no protection against deliberate tampering. Disconnect other USB storage first.

The prepared stick contains a 256 MiB NTFS file at `UNSPLIT3/POOL.IMG`. It holds a 160 MiB sparse ext4 image. Only scratch files inside the NTFS image are changed by the diagnostic. The FAT volume may also update its own metadata. Use a fresh, verified copy of the paired files. The original SHA-256 for POOL.IMG applies **only before the first boot**. Do not recopy files between boots.

1. Save work, shut down fully and use the one-time Esc menu to boot the paired SanDisk. Stay on AC. Photograph the **1 / 2 WRITE** screen. This stage writes 32 MiB and reads it back after remounting. Wait for automatic power-off.
2. Only after a first-stage PASS, leave the stick connected and use Esc to boot the same stick again. Photograph **2 / 2 VERIFY AND RECLAIM**. This stage verifies every byte left by the previous boot before deleting the sample and issuing TRIM inside the test image. Reclaim here affects the sample only.
3. After power-off remove the USB and start Mint normally. Report both screens and the return to Mint. A further USB boot after completion should display a read-only recheck. It is not a new trial.

If either boot displays CHECK, the wrong stage, a blank screen or fails to power off, stop. Leave the test files intact for diagnosis. Never accept a format or repair prompt. No installed OS or recovery partition is part of this test.

The on-screen result covers persistence and space accounting. In the [physical trial](results.txt), a later read-only check of the ext4 copy reported future mount and write times despite a successful exit. The QEMU verifier now checks the output of `e2fsck -fn` for these warnings. The USB image itself has no clock check. Preserve the firmware clock and installed OS settings while investigating any discrepancy.

## Alpine USB boot 04

**Use the already prepared SanDisk.** Keep AC connected and disconnect any other USB storage. Leave the firmware and boot order unchanged. Boot from the one-time Esc menu twice. The system runs automatically without networking, an interactive shell or a desktop.

1. Shut down Mint. Hold Esc and press Power. Select the UEFI SanDisk. Photograph **1 / 2 BOOT AND SAVE**, including the sample SHA-256 prefix and result. Wait for automatic power-off after 60 seconds.
2. Only after PASS, leave the USB connected. Boot it again from the Esc menu. Photograph **2 / 2 READ-ONLY BOOT**. Check for PASS and the same sample prefix. The sample is random, so the prefix will differ from the VM preview.
3. After power-off remove the USB and boot the original Mint installation. Keep both photographs. If the stage, checksum or result is unexpected, stop and preserve the USB. Decline any repair or format prompt.

The 256 MiB NTFS image in `UNSPLIT4/POOL.IMG` contains a 64 MiB read-only ext4 root and a separate 160 MiB sparse ext4 image mounted at `/home`. Its internal filename `root.ext4` comes from the earlier scratch fixture. The EFI program checks the root image digest before running it. It excludes NVMe and VMD modules. Like earlier builds, the EFI file is unsigned. Keep this private media in trusted hands.

The kernel switches to Alpine Linux 3.22.8. A small test init script runs as PID 1 using Alpine's shell, checks the mounts and package database, and exchanges a message with syslog. Boot one saves a random 32 MiB file and its checksum in `/home`. The shutdown program pivots into RAM, releases the nested mounts and records the next stage. Boot two uses read-only mounts throughout the storage stack. Further boots repeat verification. The initial pool digest changes after boot one.

This private build subtracts the measured eight-hour RTC offset from the running diagnostic's system time. It has no clock synchronization service or hardware clock setting step. It stops before writable mounts if the adjusted time is more than five minutes before or seven days after the init script was built. Recheck the machine's offset and rebuild if needed. Leave the computer's clock alone. This calibration is specific to the development laptop.

## Ubuntu desktop test 05

Use only the prepared SanDisk on the designated GU604VI. Keep AC connected and disconnect other USB storage. Save your work and shut Mint down normally. Leave the firmware settings alone.

1. Hold Esc while powering on. Select the UEFI SanDisk from the one-time menu. Check for **UBUNTU DESKTOP TEST / 05**. Reading and checking the USB image can take a minute.
2. At **Pick your sky**, tap **2** for Ember or **3** for Iris on the top number row. **1** selects Lagoon. If no key registers within 30 seconds, Lagoon saves automatically. No mouse or touchpad is needed. Photograph the desktop and wait for the text result. Photograph **1 / 2 BOOT AND SAVE** with the wallpaper name, input method and SHA-256 prefix. Allow 60 seconds for automatic power-off.
3. Only after PASS, boot the same SanDisk from Esc again. Leave the keyboard alone. Look for the same sky and **All pixels verified**. Photograph **2 / 2 READ-ONLY BOOT**. The wallpaper should say `disk` and the SHA-256 prefix should match boot one.
4. After automatic power-off unplug the stick and boot the original Mint installation. Keep both results. If you see CHECK, a different stage or an unexpected checksum, stop and preserve the stick. If the display stays blank, allow several minutes for automatic shutdown. Report what happened before another attempt. Decline any format or repair prompts.

This is a small Ubuntu 24.04 X11 session with a custom PID 1. It runs IceWM, a D-Bus session, Unsplit Studio and xterm as an unprivileged user. Xorg uses the firmware framebuffer through simpledrm. The original check 05 build configured only the first AT keyboard. Later desktop builds include USB keyboard support. There are no NVMe, VMD or network modules in the diagnostic. This test leaves Windows and the internal Mint installation out of the storage path. It uses the same temporary clock adjustment and seven-day limit as check 04.

The 512 MiB NTFS file `UNSPLIT5/POOL.IMG` holds a pinned 256 MiB read-only Ubuntu root and a separate 160 MiB sparse ext4 volume mounted at `/home`. Most session state stays in RAM. The first boot generates a unique 4096 × 2048 landscape and writes its 32 MiB of pixels and a checksum to the home volume. An xterm process checks the file independently. The second boot verifies the stored checksum before starting X and displays the saved pixels from read-only storage. Later boots repeat the read-only check. The pool hash in SHA256SUMS applies only before boot one.

The image uses the same unsigned EFI approach as check 04. Keep the USB under your control. The sample checksum detects accidental changes. Someone able to edit the USB can also change the checksum or replace the boot program.

## Shared space test 06

Use only the paired SanDisk on the designated laptop. Keep AC connected and remove other USB storage. Leave the firmware settings unchanged.

1. Save work, shut down Mint, hold Esc and press Power. Select the UEFI SanDisk once. Look for **SHARED SPACE TEST / 06**.
2. At **Pick the Linux load**, tap **2** on the top row. Look for **Option 2 / Keyboard**. If the key does nothing, let the 30-second timer choose option 1. The test still runs.
3. Wait for the text result. Photograph the whole result including the **Inputs** line, free space readings and **RESULT**. A blocked 24 MiB request is expected. The retry should succeed.
4. Wait for automatic power-off and remove the USB. After PASS with a prepared check 07 launcher, continue directly to Windows below. Otherwise start Mint normally. Stop on CHECK or unexpected behavior. A completed test refuses a second boot.

All writes are in the disposable 512 MiB NTFS image at `UNSPLIT6/POOL.IMG` on the USB. The pinned Ubuntu root stays read-only. The desktop reports a choice to the test in RAM. The test then runs after X exits. Options 1, 2 and 3 write 64, 80 or 96 MiB through a sparse ext4 image. A file written directly to scratch NTFS accounts for the rest of a combined 192 MiB. Linux performs both writes. The installed Windows volume stays outside this test.

The **NTFS** column shows remaining host space. The **ext4** column shows what the inner filesystem alone reports. The test checks both before admitting another 24 MiB, preserving a 40 MiB host reserve. It deletes the direct file, retries the request, verifies data, deletes the nested files, then trims ext4 and checks for space return within 1 MiB. This rule covers only the test's own writer. Arbitrary applications can still overrun a sparse image's host.

The AT and USB counts reflect detected key interfaces. Only the word `keyboard` confirms a selection reached the app. Storage can pass with `timer`. The unsigned build uses the same seven-day clock window as check 04, omits NVMe and VMD drivers, and changes the scratch image on use. Verify the initial pool hash only before use.

## Windows check 07

Use only the personally prepared, verified SanDisk that has stayed under your control. The launcher is unsigned. If anything looks different or Windows blocks execution, stop and record the message. Keep Windows security settings intact.

1. Boot the installed Windows system with the USB unplugged. Insert it once the desktop appears.
2. In File Explorer right-click `CHECK07.cmd` at the top of the USB and choose **Run as administrator**. Wait for **Report verified on USB**. A verified save means the report was read back, even if Windows reported blockers. If it fails, photograph the error. Leave the files intact.
3. Close the window and safely eject the USB. Use **Restart** and select the original Mint installation. Plug the USB back in once Mint is up. Keep it available for read-only inspection. No second USB boot is needed.

The [collector](../windows/Visit.ps1) uses the existing [Windows preflight](../windows/Unsplit.ps1). It creates only `UNSPLIT6/WINDOWS.JSON` on the paired stick. It records partition geometry, OS volume health, free space, encryption, hibernation and firmware indications, a WinRE location hint, UTC time and hashes of the pairing, GPT identities and scratch pool. It stores no recovery keys, raw disk or partition IDs, usernames or personal file listings. Keep the report private. These checks detect accidental mix-ups. They cannot authenticate an untrusted USB or prove a later shutdown was clean.

### Prepare and verify the paired visit

On the trusted Linux build host with Python 3.11 or newer and ntfs-3g tools, use the pristine local check 06 build directory. Run `python3 -IB diagnostic/visit.py out6` once. Retain `out6/visit-reference.json` off the USB. Add only the new `CHECK07.cmd` to the root of the matching prepared USB, compare its SHA-256 with the local output after ejecting and reconnecting, and confirm the original three files are unchanged. The VM verification below includes the launcher automatically when present.

After the physical run use a read-only mount of the USB on the original Mint installation, the private reference from the build and a trusted copy of this source. Allow over 416 MiB in the temporary directory for offline ext4 checks. With a sufficiently large RAM filesystem, the command is

```sh
TMPDIR=/dev/shm ./unsplit visit --usb "$readonly_usb" --reference "$private_reference"
```

The verifier checks the launcher, loader, pairing, Windows and Linux reads of the full pool, the completed 06 marker, the pinned Ubuntu image and both ext4 filesystems. It compares partition geometry and a digest of GPT IDs in offset order salted with the pairing hash. Collect the Windows report within 24 hours and check the clocks if the time is rejected. The removable boot assessment preserves the installed EFI space deficit in `installed_plan`. Exit 1 indicates a failed verification and exit 2 indicates planning blockers. Exit 0 still leaves the listed offline checks outstanding. No exit status authorizes migration or reclaim.

## Reproduce in a disposable Ubuntu 24.04 amd64 lab

Use an unprivileged account with KVM access. Tools include Python 3.12, GCC, static glibc development files, binutils, zstd, systemd-ukify, systemd-boot-efi, qemu-system-x86, OVMF, seabios, mtools, dosfstools and fdisk. Obtain the exact two Ubuntu packages recorded in [the VM results](results.txt) using authenticated APT metadata. Verify the package hashes and extract them into a new directory. Run from the source root.

```sh
mkdir kernel-tree
dpkg-deb -x linux-image-7.0.0-44-generic_7.0.0-44.44~24.04.1_amd64.deb kernel-tree
dpkg-deb -x linux-modules-7.0.0-44-generic_7.0.0-44.44~24.04.1_amd64.deb kernel-tree
python3 -IB diagnostic/build.py out --kernel kernel-tree/boot/vmlinuz-7.0.0-44-generic --modules kernel-tree
python3 -IB diagnostic/verify.py out/EFI/BOOT/BOOTX64.EFI --capture screen.png
```

For check 02 add ntfs-3g and e2fsprogs to the lab. Run each VM in sequence.

```sh
python3 -IB diagnostic/build.py out2 --storage --kernel kernel-tree/boot/vmlinuz-7.0.0-44-generic --modules kernel-tree
python3 -IB diagnostic/verify.py out2/EFI/BOOT/BOOTX64.EFI --storage --capture screen2.png
```

The builder pins the kernel and each compressed module. The compiler and EFI stub also affect the output. Repeat all three VM tests for any changed image. The verifier uses only temporary regular files for test drives and a private copy of the virtual firmware variables. The preview source archive excludes built binaries. Keep the personal USB build separate from public releases.

### Cross-boot comparison and check 03

The QEMU cycle test builds a new temporary disk for each run. Each 32 MiB sample has a distinct pattern and is checked in a separate QEMU process. A final boot verifies and deletes the last sample. The test rejects cumulative losses above 1 MiB. The sparse-journal control is expected to exceed this limit. The default reserves the journal's blocks at creation using the block map from the new ext4 template. Its journal remains enabled.

The [per-boot measurements](cycles.csv) record the two 300-cycle runs. Row zero is the starting state. Each subsequent row gives free NTFS bytes after verifying and deleting the preceding sample, then after writing the next sample. The last row has no new write. Both trials finished at the same free space. The reserved trial accounted for the journal from the start.

```sh
k=kernel-tree/boot/vmlinuz-7.0.0-44-generic
python3 -IB diagnostic/cycles.py --kernel "$k" --modules kernel-tree --count 300 --sparse-journal
python3 -IB diagnostic/cycles.py --kernel "$k" --modules kernel-tree --count 300
```

The following commands create the paired USB files in a new build directory and test virtual media only. A fresh random pairing marker makes the files build-specific. The two setup cycles initialize the new scratch volume. The diagnostic does not format any device.

```sh
python3 -IB diagnostic/cycles.py --kernel "$k" --modules kernel-tree --count 2 --usb out3
python3 -IB diagnostic/persistence.py out3 --mismatch
python3 -IB diagnostic/persistence.py out3
```

### Check 04 lab

Add GNU tar and libssl-dev. Use the same pinned kernel, the Ubuntu module tree and the [Alpine x86-64 minirootfs](https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/x86_64/alpine-minirootfs-3.22.8-x86_64.tar.gz). The builder checks the archive digest before extracting it. Run from the source root.

```sh
k=kernel-tree/boot/vmlinuz-7.0.0-44-generic
python3 -IB diagnostic/cycles.py --kernel "$k" --modules kernel-tree --count 2 \
    --usb out4 --alpine alpine-minirootfs-3.22.8-x86_64.tar.gz
python3 -IB diagnostic/persistence.py out4 --alpine --mismatch
python3 -IB diagnostic/persistence.py out4 --alpine --fault tamper
python3 -IB diagnostic/persistence.py out4 --alpine --fault early
python3 -IB diagnostic/persistence.py out4 --alpine --fault clock
python3 -IB diagnostic/persistence.py out4 --alpine
```

Each command uses fresh virtual media. Negative trials require the expected refusal before switching roots and no change to either drive. The normal run compares the full sample digest after each shutdown, checks both filesystems offline and requires an unchanged USB on boot two. See the [trial record](results.txt).

### Check 05 lab

Add pkg-config, libcairo2-dev and libx11-dev to the check 04 build tools. Use Ubuntu 24.04 amd64 main and universe with updates and security packages. The build extracts only the packages in [desktop.sha256](desktop.sha256). Obtain those exact versions from authenticated APT metadata or a matching Ubuntu snapshot. A newer package with the same name will fail verification. This build does not use the Alpine archive.

```sh
mkdir gui screens
(
    cd gui
    sed -E 's/^[0-9a-f]+  //; s/_[^_]+\.deb$//; s/_/=/; s/%3a/:/g' ../diagnostic/desktop.sha256 |
        xargs apt-get download
    sha256sum -c ../diagnostic/desktop.sha256
)
k=kernel-tree/boot/vmlinuz-7.0.0-44-generic
python3 -IB diagnostic/cycles.py --kernel "$k" --modules kernel-tree --count 2 \
    --usb out5 --desktop "$PWD/gui"
python3 -IB diagnostic/persistence.py out5 --desktop --key 2 --capture screens
python3 -IB diagnostic/persistence.py out5 --desktop --key 1
python3 -IB diagnostic/persistence.py out5 --desktop --key 3
python3 -IB diagnostic/persistence.py out5 --desktop
python3 -IB diagnostic/persistence.py out5 --desktop --mismatch
for fault in tamper early clock sample; do
    python3 -IB diagnostic/persistence.py out5 --desktop --fault "$fault" || exit 1
done
```

The verifier sends keys through QEMU or waits for the timer. It checks the selection against the saved first pixel, compares the full SHA-256 across boots and checks the root image and both ext4 filesystems offline. The sample fault flips one bit in a unique page of saved pixel data between boots. Its second boot must refuse the damaged file before starting X. All disk changes for these lab commands are confined to disposable files. Keep the personal USB build private.

### Check 06 lab

Use the kernel tree and pinned package directory from the check 05 build instructions. Start directly with a fresh check 06 image.

```sh
mkdir screens6
k=kernel-tree/boot/vmlinuz-7.0.0-44-generic
python3 -IB diagnostic/cycles.py --kernel "$k" --modules kernel-tree --count 2 \
    --usb out6 --desktop "$PWD/gui" --share
python3 -IB diagnostic/persistence.py out6 --share --keyboard usb --key 2 --capture screens6
python3 -IB diagnostic/persistence.py out6 --share --keyboard at --key 1
python3 -IB diagnostic/persistence.py out6 --share --keyboard both --key 3
python3 -IB diagnostic/persistence.py out6 --share --keyboard none
python3 -IB diagnostic/persistence.py out6 --share --mismatch
for fault in tamper early clock full replay; do
    python3 -IB diagnostic/persistence.py out6 --share --fault "$fault" || exit 1
done
```

Each invocation uses new disposable drives. The full case consumes 16 MiB before boot to leave too little headroom. Replay runs one successful timer boot and then tries to run again. Each refusal must leave the entire virtual USB unchanged.
