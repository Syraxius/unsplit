# Unsplit for Windows

Start with the [release notes and recovery steps](../../docs/ALPHA.md). Check the installer hash and GitHub attestation before running the unsigned EXE. Qualification downloads are for independent testers.

Use the Windows installer on a backed-up PC. Setup adds the app and a Start shortcut. Boot changes have their own confirmation. Use **Unsplit** from Start. **Unsplit Preview** is the separate legacy planning app.

### Repair or remove the Windows app

Open **Settings → Apps → Installed apps → Unsplit → Uninstall**. The publisher is **syraxius**. You can also reopen the matching installer and choose **Repair app** or **Uninstall app**. Run a newer installer to upgrade.

Uninstalling removes the Windows management app and its shortcut for all users. Your Linux installations, startup profiles, enrolled keys and boot menu remain in place. To restore the Windows boot order first, use the app's boot menu controls or **Secure Boot → Manage startup → Recovery options** for a signed menu.

For unattended installation, run `Unsplit-Setup.exe /quiet` as administrator. Use `/repair /quiet` or `/uninstall /quiet` with the same version. Setup leaves restarting to you.

### Clean install from an ISO

1. Leave **Open Unsplit after this window closes** checked. Drop a trusted x86-64 Linux ISO onto **Get started** or choose **Choose ISO**. Keep it on C:.
2. Compare the SHA-256 shown with the publisher’s website. Unsplit blocks a mismatch for a known filename. For other files a calculated checksum alone cannot authenticate the publisher. Follow the distribution’s verification instructions, such as [Mint’s ISO guide](https://linuxmint-installation-guide.readthedocs.io/en/latest/verify.html).
3. Choose **Continue**. Unsplit checks the temporary virtualized environment. Leave **Advanced** alone for the default 32 GiB setup disk. If Ubuntu denies virtualization access, **Allow once** starts a WSL helper as root, drops to your regular Ubuntu account with the KVM group and runs just this operation. It leaves account permissions unchanged.
4. Choose **Start installer**. Install your distribution in a temporary virtualized environment using its own setup wizard. The wizard sees a blank installation disk and read-only media. It has no network, physical drives, existing images or host firmware variables. **Erase disk** applies only to the blank disk inside this wizard. Choose an offline installation with EFI and plain ext4 for the widest compatibility.
5. Shut down inside Linux. Unsplit returns to **Manage OS**. A normal exit alone does not establish that installation succeeded.

### Migrate existing Linux

Select **Migrate existing Linux** on Get started. Approve Windows access, confirm the Linux partition and select **Copy to Windows**. If you have multiple Linux partitions, verify the partition number, offset and size. The source must be offline. Do not use a Windows filesystem driver to mount it during copying.

The reader copies the entire clean ext4 filesystem, including unused blocks, to a private file on C:. It compares the source header again and verifies a SHA-256 readback. The source disk is opened read-only. Windows stays running. This path supports one Linux root on the Windows GPT disk with a UUID-based root entry, systemd and a supported kernel. Separate home and boot filesystems, encrypted roots and LVM are unsupported. A separate EFI mount and swap entry can be skipped. The Linux layout is checked during preparation.

Keep your original partition and a separate backup. The app never deletes, resizes or reclaims partitions in this flow. The migration file is a separate copy, so later changes on the original are independent. Allow the full filesystem capacity plus 43 GiB on C: for copying. Native preparation also needs working space. The Windows reader still needs a hardware trial.

### Verify and activate

With **Secure Boot on**, follow [signed startup](../../docs/BOOT-SAFETY.md#signed-startup). The native requirements page offers **Prepare to sign**. A trusted builder must return a matching profile. Use **Secure Boot → Manage startup** for owner approval, tests and recovery.

The earlier paired Mint 22.3 installation appears under **Installed OSes** when its completion record and 882 GiB image are present. The listed size is the image capacity. The app reads directory metadata without opening the protected disk. **Manage OS → Manage startup** can import a matching profile for the existing menu. A working menu needs no new enrollment. The app keeps this image separate from unfinished installations and temporary files.

With **hibernation enabled**, choose a one-time boot from Windows and use **Restart** immediately. Windows Boot Manager stays first. Each session needs a fresh request. Encrypted installations also use this Windows-first flow.

The steps below describe the regular unencrypted path when Secure Boot and hibernation are already off.

1. In **Manage OS**, choose **Check and prepare**. Review the native requirements and back up your PC. Only boot a system you trust. It will have full access to this PC.
2. Choose **Boot once** and allow Windows administrator access. Progress stays on the checklist. Unsplit reads the installation in isolation, builds a sparse ext4 root, verifies it and adds startup files under EFI\UnsplitOS. The setup disk can contain multiple partitions and a different filesystem, so conversion may need temporary space. After Windows confirms the one-time boot request, Unsplit removes the matching temporary files. It leaves the original ISO or Linux partition untouched. If the source changed or cleanup failed, review **Temporary files** under **Installed OSes**.
3. On **Restart your computer now**, save your work and restart, or choose **Later**. Linux is selected for one restart. You can choose Windows instead. Sign in, check your display, network and apps, then shut down normally. If you see STOP 09, leave power connected and return to Windows after power-off. Preserve the session marker for offline checks.
4. Sign back into the same Windows account. A one-time startup entry reopens Unsplit at **Ready to activate** after a successful trial. Choose **Activate** to add Linux to the menu or **Delete OS** to remove it. Activation rechecks the image, EFI files and clean shutdown record. If startup apps are blocked, use **Installed OSes → Manage OS**.
5. **Boot menu** shares settings with GRUB. The default is to remember the last regular selection and wait five seconds. Pick a fixed OS, change the countdown or wait indefinitely. A trial starts with five seconds and leaves the saved selection alone. **Advanced** installs or removes the Unsplit firmware entry, or shows the menu once without a countdown. Removal preserves Linux and the EFI files.
6. **Hide from menu** keeps a system available for one-time boots. **Delete OS** requires its full name and removes only the selected copy. Deleting the last native system also removes its firmware entry. Removing the Windows app leaves the installed systems and loader in place.

### What appears after selection

The blue Unsplit menu clears when you choose an OS. Windows Boot Manager controls Windows startup. A PC may show its [manufacturer’s logo](https://learn.microsoft.com/en-us/windows-hardware/drivers/bringup/boot-screen-components). Linux receives `quiet splash` and can use its own [Plymouth](https://manpages.ubuntu.com/manpages/noble/man1/plymouth.1.html) theme. A brief blank screen or storage checks can appear before graphics start. Systems without a splash service may stay in text mode. Unsplit does not install themes or change firmware logos.

### Shared storage

Both supported paths create a sparse native image on NTFS. Setup uses a 16–128 GiB disk. On first native boot the new ext4 filesystem grows to the Windows partition size minus 42 GiB, rounded down to whole GiB and capped at 1 TiB. On each boot, Unsplit trims large unused ranges and reserves ext4 blocks to account for space consumed outside Linux. This requires space for filesystem metadata, Windows headroom and at least 1 GiB left to use inside Linux. A failed check stops before handing over to the installed system. Return to Windows and review the failure before retrying.

Original partitions stay separate. Temporary files also consume space until cleanup succeeds. The new loader does not convert previously published fixed-size images.

### Requirements and limits

Keep your current security settings. Check [startup options](../../docs/BOOT-SAFETY.md#startup-options) before choosing a distribution. Encrypted boot requires separate review and TPM pairing.

* Setup needs a signed-in Windows desktop, an ordinary Ubuntu account on WSL 2, WSLg, Python 3, hardware virtualization exposed to KVM and the setup packages. See [Microsoft’s WSL installation guide](https://learn.microsoft.com/en-us/windows/wsl/install). In Ubuntu install the dependencies with `sudo apt install python3 qemu-system-x86 qemu-system-gui ovmf`. A missing KVM device cannot be fixed by a permission grant.
* Native boot requires Windows 11 x64, AC power, GPT, a healthy NTFS C: and the system EFI partition on the same disk. Secure Boot needs a signed profile. Hibernation restricts startup to one-time switches. Unsplit checks these settings and leaves them unchanged.
* For the default size, allow 76 GiB plus the ISO for setup. Native preparation needs 107 GiB free on C: plus working space in WSL. For other capacities allow twice the chosen GiB plus 43 GiB. Leave at least 24 MiB on EFI after staging.
* The ISO converter supports selected systemd layouts including ext4, Btrfs subvolumes and some XFS installations. It preserves the original fstab as /etc/fstab.unsplit-original and combines supported local mounts into one ext4 root. It does not migrate swap partitions, snapshots or firmware variables. Unsupported layouts stop preparation.
* Kernel and driver updates require manual review. The installer refuses an unrecognized EFI loader, including an incompatible earlier build. Keep Windows Boot Manager available. The Windows reader, firmware changes and full removal still need testing on physical Windows hardware.

### Build and verify locally

The [pinned Debian build](../../docs/RELEASE.md#rebuild-the-native-installer) includes the same checks as CI and packages matching third-party sources. The following commands cover a developer build.

Use a trusted Debian builder with a matching kernel and modules, Mono, wixl, msitools, librsvg, Xvfb, xauth, GCC with static libc, GRUB EFI tools, static BusyBox, rsync, kmod, cpio, libhivex-dev, libhivex-bin, NTFS-3G, e2fsprogs, util-linux and gzip, xz and zstd. Run from the repository root with one specific kernel version.

Build the graphical menu from Debian GRUB 2.12-9+deb13u4 on x86-64. Place the original tarball, Debian tarball and .dsc together in GRUB_SOURCE. The script pins all three by SHA-256 and compares the unpatched modules with the installed Debian EFI modules before applying the display patch. Install the GRUB build dependencies, including unifont, fonts-dejavu-core, autoconf, bison, flex, gawk, gettext and the FreeType headers. Choose a fresh output directory. Set UNSPLIT_GRUB_DISPLAY for a different module location.

```sh
bash installer/iso/build-display.sh GRUB_SOURCE dist/grub-display
python3 -B installer/build.py OUTPUT --native-iso-kernel /boot/vmlinuz-VERSION
python3 -B installer/verify.py OUTPUT --native-iso
python3 -B verify_release.py
```

Use the native build command above. Omitting the kernel flag builds the legacy planning preview. The native verifier checks the extracted MSI, catalog, EFI templates and the regular, restart and protected converters. It rejects development commands, test screens, legacy Mint resources and lab-only messages in the native payload. UI checks run in a separate test executable. Guest header checks alone cannot establish a trusted build. Use trusted local inputs and keep this unsigned binary for local evaluation. The source archive excludes guest binaries and user images.

## Earlier Windows preview

Choose **Install from ISO** with a trusted offline ISO and its publisher checksum. This separate preview saves the disk under ~/Unsplit in Ubuntu. It has no native boot action.

## Reproducing the setup tests

On a disposable Linux or WSL test host with KVM, use an ordinary user and a private working directory. Run from installer/iso. Check the publisher signatures and release versions separately before using catalog.json. Provisioning is deliberately limited to the pinned media.

1. Run `python3 -B stock_trial.py MEDIA RESULTS --wait 165`. This starts the unmodified UEFI media, verifies the emulator's block device inventory and records screenshots via a private Unix socket. Inspect the screenshots. No partition choices are made.
2. Build the deployment guest with `python3 -B build_guest.py GUEST /boot/vmlinuz-VERSION` in a disposable Debian builder with matched modules, BusyBox static, coreutils, kmod, cpio, util-linux, e2fsprogs and compression tools. Verify the guest checksums when transferring it.
3. Run `python3 -IB vm.py MEDIA/NAME.iso SHA256 OUTPUT --size 20 --guest GUEST`. The separate guest checks that it sees a blank, serial-tagged virtio disk and a read-only CD, builds ext4, extracts the vendor filesystem layers, prepares the kernel and driver list, and runs e2fsck offline. Never execute deploy-init directly. This tests an Unsplit provisioning path, not the vendor's interactive install wizard.
4. Use `export_trial.py SOURCE DESTINATION` only with those known, freshly generated lab disks. Untrusted disk contents must stay in a VM. Retain the receipt, kernel, module hashes and logs.

For new live-image hardware trials, first confirm whether the PC uses a local-time hardware clock. If so, pass the corresponding IANA zone to the guest builder, for example `--local-rtc-zone Asia/Singapore`. The deployment guest writes the local-time convention and zone into the new root so that the early clock check runs before Windows storage becomes writable. The option has no effect on a copied guest installation or the PC's clock settings. An omitted zone preserves the vendor defaults. Check the clock again after a time-zone or daylight-saving change.

## Private paired qualification only

These earlier paired hardware tests have separate tooling. The ISO workflow above uses its own installer and menu.

* native.py adapts a separately verified, machine-paired trial image. It preserves the post-reclaim disk fingerprint, AC, NTFS, identity, space, shutdown and marker checks. It never installs the image. Never accept an untrusted seed or a checksum supplied by that seed.
* rehearse.py boots the actual kernel and initial RAM disk against a simulated machine with a mismatched disk. Expect a refusal.
* snapshot.py builds an alternate test-only initial RAM disk for an isolated NVMe snapshot of the installed root. This checks the desktop and return probe separately from Windows storage. Only the simulator uses the alternate RAM disk.
* Check that the same X11 or Wayland session reports an active greeter and an active state. An active background manager can coexist with a greeter that is still opening. The Fedora KDE test accepts the first-run Plasma setup session separately. Neither outcome proves a user can sign in.
* Trial.cs is a private lab tool for one EFI boot on an independently checked PC. It needs an external safety check of all boot paths, security settings, power, disk identity, image transfer, Windows shutdown state and available space. It checks for an existing BootNext, uses a separate EFI file and reads back both the hash and temporary boot selection. Retire only a matching unused slot and file after verifying the return to Windows.
* The probe is injected at runtime in /run. It records the installed kernel, root mount, session, units and hardware in /var/lib/unsplit/native-report and requests a normal reboot. No SSH credentials, network service or reusable test user are added. A failure before systemd can still require local recovery. Stop on an unclosed session, a dirty host, changed boot files or a missing report. Never clear the active marker as a shortcut.

These short tests do not cover a user login, updates, driver packages, normal long-term use or the safety of arbitrary ISO-to-native conversion.

## Installation conversion and regression tests

See the [test matrix and open issues](RESULTS.md). Only use trusted media. A Linux guest has full control of the content on its own virtual disk.

* To test the vendor installer, run `python3 -B debian_trial.py PATH_TO_DEBIAN_NETINST RESULTS --guest GUEST`. It checks the pinned official Debian 13.8.0 amd64 netinst ISO and uses [Debian preseeding](https://www.debian.org/releases/trixie/amd64/apbs04.en.html) in a disposable VM. It tests whole-disk installation, a disk-only UEFI boot, and a second, isolated copy. It leaves no usable login credential. Only use the generated preconfiguration inside this harness.
* To test a stopped installation from the Windows app, run `python3 -B import_vm.py PATH_TO_SYSTEM_RAW GUEST RESULTS`. The source is opened read-only and locked. The emulator presents the disk read-only alongside a new 20 GiB target. The guest requires GPT, one clean ext4 root, one FAT EFI partition, optional swap, matching UUIDs in fstab and one kernel. Additional mounts, encryption and unsupported layouts stop the copy. A narrow exception covers Debian's inactive installer CD mount. Keep the original VM. A test copy has a new UUID, a minimal fstab and no guest EFI or swap partitions. SSH services and live-session startup are masked. Normal user files and credentials may still be present. Protect these images as personal data.
* For local lab use only, build from the repository root with `python3 -B installer/build.py OUTPUT --iso-guest GUEST`. Use only a guest built locally from trusted sources. The matching checksum file checks transfer integrity. Do not redistribute this binary.
* The conversion tool writes a lab-only receipt. Only the known, newly created Debian regression fixture can be used for a converted-root simulation. Native staging of such copies is disabled. Do not use host filesystem utilities to inspect disks from unknown sources.
* Run `python3 -B nested.py ASSETS DEPLOYMENT NEW_LOG` with a trusted lab deployment and its paired boot assets after the direct tests. It requires a disposable scratch directory with 26 GiB free, KVM, OVMF, the emulator, NTFS-3G tools and the boot build dependencies. It creates a fresh NTFS file and exercises the Linux loop mount, return probe, full filesystem check, session markers and NTFS close. Its simulated disk has no real Windows files or partition table. The private firmware tool needs the resulting `.nested` record alongside the exact EFI file. The record is an operator check, not a signature. Independently verify the loader and boot paths.
