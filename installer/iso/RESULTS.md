# ISO qualification results

## Graphical boot menu

The general loader embeds the Unsplit theme, startup screens and the four modified GRUB modules. It uses the firmware resolution and sizes the menu from the measured display. The observer checks the firmware logo region or a central sample. It waits for 300 ms of stillness, with a 2.5 second observation limit and a keyboard override. A short repaint window covers late firmware draws. Text mode is the fallback if the graphical terminal cannot start.

Under OVMF the graphical loader kept the requested 2560 × 1600 mode. A synthetic logo that changed for 900 ms settled before the first menu draw. A later injected pixel was cleared without a keypress. A separate fixture populated all 16 slots to check scrolling and long names. Only the Debian slot contained a bootable test installation. This exercise does not establish behavior on every physical display or firmware.

## Native boot selection

We converted two Debian 13.8 installations, one from an installed ISO disk and one from an offline ext4 partition. Both used read-only sources and smaller scratch-space allowances than the Windows release. The 42 GiB reserve on the Windows volume stayed in effect.

Each 16 GiB setup image grew to a 69 GiB sparse root on its own disposable GPT disk with NTFS. The hidden trial selected Linux automatically. It left Windows selected on the next boot. After we enabled the entry and selected Linux, the third boot remembered Linux. All six boots reached login. Every shutdown recorded the matching filesystem ID, cleared the active marker and passed the offline read-only ext4 check.

| Free ext4 blocks in GiB, including root reserves | ISO install | Partition copy |
| --- | ---: | ---: |
| Initial boot | 67.24 | 67.25 |
| After a 4 GiB file was added to NTFS | 65.22 | 65.23 |
| After the file was removed | 67.24 | 67.25 |

The first 2 GiB of the simulated download used slack left by rounding and ext4 overhead. At the tightest point, NTFS still had over 42 GiB more free than ext4. The ISO installation used about 532 MiB of physical space for its 69 GiB image after the first shutdown. This depends on the installed software.

In a separate menu test, GRUB wrote a fixed Linux default and disabled the countdown. A one-time menu request waited for input and marked the request consumed. The Windows parser read the resized ext4 header and the saved GRUB selection from the lab disk under Mono.

These tests used OVMF, emulated NVMe and Linux NTFS3. The lab used a sparse file copy on Linux. Windows sparse file creation, physical partition reads, administrator prompts, automatic return at Windows sign-in and firmware changes on a physical PC still need Windows testing.

## Sequential I/O

Compare two 2 GiB ext4 filesystems under the same Debian 6.12.117 kernel with four virtual CPUs and 4 GiB RAM. One uses a raw emulated NVMe disk. The second uses a preallocated file on NTFS3 with the Linux loop driver. Both host images run with cache=none. Transfer 512 MiB of random data from RAM with 1 MiB requests, flush and sync, drop guest caches, read sequentially, and verify the checksum. Alternate which layout goes first in each pair. The timer uses /proc/uptime at 10 ms resolution.

| Layout and operation | Run 1 | Run 2 | Run 3 | Run 4 | Median (MiB/s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Plain write | 1383.8 | 1312.8 | 1383.8 | 1280.0 | 1348.3 |
| Nested write | 1312.8 | 1383.8 | 1312.8 | 1347.4 | 1330.1 |
| Plain read | 2133.3 | 2048.0 | 2048.0 | 2048.0 | 2048.0 |
| Nested read | 1969.2 | 1896.3 | 1896.3 | 1969.2 | 1932.8 |

Run \`python3 -B installer/iso/io_lab.py CONVERSION_DIRECTORY\` on the Linux build host with KVM and a trusted converted kernel and ramdisk. The test creates only disposable disk images. The ratios describe this sequential workload. They do not establish physical SSD performance, latency, random I/O, gaming compatibility or throughput under storage pressure.

## Standalone native installer

| Check | Evidence | Scope |
| --- | --- | --- |
| Interactive installer | Debian 13.8 graphical language selection changed via the down arrow and via a pointer click. A separate Linux input test observed the AT keyboard, absolute tablet movement and a left click. | GTK in a private virtual X display, with the unmodified Debian ISO for the wizard test. No signed-in Windows desktop trial. |
| Installed Debian disk | The saved Debian vendor-install disk converted with the MSI launcher on the ASUS in WSL. Windows checked the hashes of the 16 GiB copy, kernel and initramfs, the filesystem identity, directory protection and machine preflight. The original disk hash stayed unchanged. | Headless conversion on Windows. No EFI write or physical boot of this build. |
| Native handoff | Two successive GRUB boots of the converted Debian system on a disposable GPT disk with NTFS reached login and closed with matching receipts and clean offline ext4 checks. The Windows code emitted the EFI pairing, GRUB environment and checksums. | OVMF and emulated NVMe. No Windows OS was installed in this fixture. |
| Btrfs layout | Repacked the Debian test root with separate @ and @home subvolumes, a PARTUUID path and a filesystem label. Verified a home file survived, then repeated both UEFI boot and shutdown cycles. | Synthetic filesystem variation. This does not qualify a second vendor installer. |

The graphical wizard exercise and the completed Debian installation below were separate tests. The application never injects the Debian regression test's answers into an interactive ISO. The initial direct-to-Windows virtual block target stalled during testing. The converter now runs inside WSL and streams finished files to a fresh Windows staging directory. The original VM remains intact.

For a repeat test on a disposable Linux KVM host, run `python3 -B installer/iso/native_lab.py CONVERTED_DIRECTORY NATIVE_EFI NEW_RESULTS_DIRECTORY` with a trusted test conversion and the unpaired EFI template. The harness uses a fresh regular file, FAT tools, sfdisk, Mono, QEMU and OVMF. Check the login screenshots as well as all three offline reports. The harness selects the first Linux entry and sends Ctrl+Alt+Delete after the login screen has had time to load.

## Earlier live image tests

These development results cover one ASUS GU604VI. The nine desktop images use the exact SHA-256 pins in [catalog.json](catalog.json). Publisher signature checks preceded the tests.

| Media | Unmodified live ISO in a VM | Installed filesystem in an NVMe snapshot | ASUS one-time boot and return to Windows | HDMI at greeter or setup |
| --- | --- | --- | --- | --- |
| Mint 22.3 Cinnamon | Desktop | Greeter | Passed | Disabled |
| Mint 22.3 MATE | Desktop | Greeter | Passed | Disabled |
| Mint 22.3 Xfce | Desktop | Greeter | Passed | Disabled |
| Debian Live 13.8 GNOME | Desktop | Greeter | Passed | Enabled |
| Debian Live 13.8 KDE | Desktop | Greeter | Passed | Disabled |
| Ubuntu Desktop 24.04.5.1 | Desktop or setup | Greeter | Passed | Enabled |
| Kubuntu 24.04.5 | Desktop or setup | Greeter | Passed | Disabled |
| Fedora Workstation 45 | Desktop or setup | Greeter | Passed on retry | Enabled |
| Fedora KDE 45 | Desktop or setup | Plasma setup | Passed | Enabled |

The desktop tests exercised the live media and a separate automated extraction of each vendor filesystem. They did not drive all nine vendor setup wizards. Each new 20 GiB ext4 image passed a full read-only check before the trial. The original boot images also rejected a foreign simulated partition layout. None of these observations certify partition reclamation, an interactive login, suspend, kernel updates or external display behavior after login.

Ubuntu Desktop reached a greeter on the first snapshot attempt but its graphical target was still inactive at the 60-second check. The next snapshot and the hardware run passed. A slow boot can therefore fail this test even after a greeter appears.

In the first Debian KDE snapshot the greeter was still opening. A separate background manager was active. The original parser combined their states incorrectly. The probe now waits for the graphical session, and the parser requires its type, class, activity and state to agree within a single session. Two new Debian KDE snapshots and a separate boot on simulated NTFS passed. All nine saved hardware reports pass the stricter parser. The additional wait was tested in simulation only.

All nine physical boots reported an active display manager, graphical target, D-Bus and udev with a writable ext4 loop root. Eight reached a greeter. Fedora KDE reached the first-run Plasma setup session. The kernel reported the internal panel enabled and HDMI connected for all nine. Four enabled HDMI at that point. These are software observations without visual confirmation.

For each successful run Windows returned with the matching closure record, no active marker and no NTFS dirty flag. The offline ext4 checks passed. Each temporary EFI entry and loader was retired after verification. The original Windows, Unsplit and Mint boot files matched their preflight hashes and the firmware boot order was unchanged.

## Fedora shutdown incident

The original Fedora Workstation trial reached a Wayland greeter with both displays enabled. The laptop powered off without returning to Windows. The active marker remained and there was no closure record. A full read-only ext4 check and an online Windows volume scan passed. We retained that image and its marker separately. There is no direct record of the last shutdown step on the laptop.

Both original Fedora images reproduced a permission failure reading the active session marker when shutting down on a disposable NTFS volume. Direct ext4 snapshots had missed this. Both rebuilt images completed an isolated ext4-on-NTFS boot and checked shutdown with SELinux enforcing. The dedicated checker uses the distribution's standard filesystem checker label in the private RAM disk. It does not install a policy module or change enforcement. The fresh images also use the laptop's local-time clock convention to avoid an eight-hour timestamp offset.

Both fresh Fedora images then booted on the laptop with SELinux enforcing and returned to Windows unattended. Each passed the full offline ext4 check and the Windows online NTFS scan. The earlier unclosed Workstation attempt remains a separate failure.

## Actual vendor installation

A separate Debian 13.8.0 amd64 netinst test ran Debian Installer with unattended partitioning in an isolated VM. Debian created an EFI system partition, one ext4 root and swap. The installed VM booted to a text login prompt using its private EFI variables with the ISO removed. A second guest received that disk read-only and copied just the Linux root to a fresh 20 GiB image. The converted system booted inside an emulated NVMe drive containing NTFS. Both minimal and D-Bus-enabled variants reached the console and completed the ext4, loop, marker and NTFS shutdown sequence. This is a simulator result only.

## Windows UI scope

The earlier graphical launcher was exercised under a virtual X display. A Windows SSH session had no usable WSLg display. The current Windows screens were rendered under Mono with sample inventory and installation data. The interactive workflow still needs a signed-in Windows desktop test. The app no longer offers a virtualized restart of an installed system. Check and prepare reads the installation offline, then requires approval to add a one-time native boot.
