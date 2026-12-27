# Unsplit on Windows

**Guest lab only.** This is a boot-start kernel driver that rewrites disk requests. Keep it in the disposable QEMU guest. Never install it on a working PC or reuse the guest startup script on physical media.

The [dual-boot lab](native/README.md) extends these preinstallation tests through an installed Windows 11 desktop, an Alpine Linux root and shared-space exhaustion. The instructions below reproduce the smaller driver and recovery tests independently.

## What Windows saw

The [recorded runs](results.txt) use Windows 11 Enterprise LTSC evaluation media. The setup test uses DiskPart inside the Windows Setup boot image with a scripted shell. The recovery test boots the WinRE image extracted from the OS image. Neither test runs the graphical installer or completes a Windows installation.

| Cold boot | Disk 0 length in bytes | Observation |
| --- | ---: | --- |
| Setup PE without Unsplit | 85,932,900,352 | Control with both guards visible |
| Setup PE with Unsplit | 85,899,345,920 | Blank disk, then GPT, EFI, MSR and NTFS |
| WinRE with Unsplit | 85,899,345,920 | Same partition IDs and marker file on NTFS |
| WinPE booted from the NTFS clone | 85,899,345,920 | USB removed, original marker read, new report written |

DiskPart rounds both sizes to 80 GB. The [read-only probe](probe.c) checks the exact byte count with `IOCTL_DISK_GET_LENGTH_INFO`. The SATA target is Disk 0. In the first three runs Disk 1 is a separate 1 GiB virtual USB stick containing the boot environment and log. QEMU always supplies the full backing disk to the SATA controller.

The 512-byte sectors at each end of the backing disk form two 16 MiB guards. The lab fills one with `0x5a` and the other with `0xa5`. After shutdown the [host verifier](fixture.py) checks both guards byte for byte. It reads the protective MBR and both GPT headers directly from the backing file, checks header and partition-array CRCs, compares tables and checks partition types, bounds and filesystem signatures. The primary and backup GPT headers landed at physical sectors **32,769** and **167,804,927**.

## What the filter changes

[filter.c](filter.c) registers a WDM lower disk-class filter in the offline guest image. It attaches only to the synthetic SATA hardware ID recorded in this lab. The standard Windows disk and AHCI drivers remain in place. [window.h](window.h) implements one fixed interval.

```text
physical      [16 MiB guard][           80 GiB           ][16 MiB guard]
logical                     [0 ... 167,772,159 sectors   ]
physical LBA = logical LBA + 32,768
```

The filter checks the real geometry on READ CAPACITY, shortens the reply, translates READ/WRITE(10/16) and restores request addresses on completion for retries. It forwards flushes and preserves FUA bits. It rejects unrecognised SCSI opcodes and selected direct commands including TRIM. QEMU also ignores discard for this fixture. The preflight requires the expected product, serial, capacity, empty partition layout and zero bytes in the first and last 64 KiB before invoking the creation script.

These observations establish the ordinary disk-class path only. A missing filter exposes the original device. The test does not establish protection against direct controller access, alternate IOCTL paths, malicious software, power loss, paging, hibernation or crash dumps. The mapper has no allocator, deallocation protocol or shared free-space accounting. Software emulation cannot establish native performance.

## Reproduce

For fast checks, from this directory run the portable C tests and the Lean specification independently.

```sh
testdir=$(mktemp -d)
cc -std=c11 -Wall -Wextra -Werror -O2 test_window.c -o "$testdir/test-window"
"$testdir/test-window"
lean Window.lean
```

[Window.lean](Window.lean) was checked with Lean 4.16.0. It proves the acceptance condition, exclusion of the guards, 32-bit address fit, inverse translation and preservation of disjoint intervals for a natural-number model. The C tests exercise the same translation code compiled into the driver, including malformed requests and retry restoration. A proof connecting the C implementation and the model remains open.

For the VM test, use an unprivileged account on Ubuntu 24.04 x86-64 with Python 3.12, room for two 4 GiB VMs and at least 10 GiB of temporary storage on a filesystem supporting sparse files. The tested tools come from `7zip`, `clang-18`, `lld-18`, `gcc-mingw-w64-x86-64-posix`, `openssl`, `osslsigncode`, `python3-hivex`, `wimtools`, `dosfstools`, `mtools`, `qemu-system-x86`, `ovmf` and `seabios`.

Supply these files locally. [lab.py](lab.py) pins the SHA-256 of each input because the guest image paths, BCD entry and registry edits are specific to this build.

1. [Windows 11 Enterprise LTSC Evaluation](https://www.microsoft.com/en-us/evalcenter/download-windows-11-enterprise), US English x64, `26100.1742.240906-0331.ge_release_svc_refresh_CLIENT_LTSC_EVAL_x64FRE_en-us.iso`.
2. [Microsoft.Windows.SDK.CPP 10.0.26100.6584](https://www.nuget.org/packages/Microsoft.Windows.SDK.CPP/10.0.26100.6584).
3. [Microsoft.Windows.WDK.x64 10.0.26100.6584](https://www.nuget.org/packages/Microsoft.Windows.WDK.x64/10.0.26100.6584).

```sh
python3 -B lab.py /path/to/windows.iso /path/to/sdk.nupkg /path/to/wdk.nupkg
```

The launcher builds the filter, makes a temporary signing key and enables [test signing](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/how-to-install-test-signed-driver-for-setup-and-boot) only in the filtered guests. It uses private OVMF variables, software emulation, no network, and new sparse disk files. Each VM has a twenty-minute timeout. The private work directory is removed at exit. The main test ends with `PASS Windows Setup PE and WinRE fixed-offset test`.

Boot time under software emulation varied considerably. One experimental guest stopped with `IO1_INITIALIZATION_FAILED` and a separate repeat run exceeded the earlier ten-minute timeout. Count only completed guest reports and successful host checks. An intact guard after a timeout alone is inconclusive.

### Direct UEFI boot from NTFS

Append `--flat` to run a separate [WinPE flat boot](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/winpe-install-on-a-hard-drive--flat-boot-or-non-ram) experiment. This needs `ntfs-3g`, sparse range support (`SEEK_DATA` and `SEEK_HOLE`) and about 10 GiB more temporary storage. The runner clones the tested disk, applies WinPE to its NTFS partition with wimlib and runs Windows BCDBoot inside a guest. It then removes the virtual USB stick and uses fresh UEFI variables.

The filter starts too late to help firmware find the Windows loader. [flat.py](flat.py) writes a second GPT into the two reserved regions of the clone. Its entries point at the **physical** locations of the same partitions, preserving their GUIDs. UEFI and Windows Boot Manager can use that table before the Windows driver comes online. The filter then exposes the inner table at the expected logical sectors.

For this stage the verifier snapshots the outer GPT and remaining guard bytes **after** creating the outer table and compares them after boot. It also checks the original inner GPT and reads the new Windows probe report from NTFS after shutdown. Success ends with `PASS direct UEFI boot of WinPE from shifted NTFS`.

The outer GPT exposes the partitions to other disk tools. Moving a partition makes the tables disagree. This static experiment cannot boot an arbitrary fragmented thin volume, prevent access through an unfiltered boot, or safely handle repartitioning.

## Shipping and game compatibility

Keep test builds off gaming PCs. [BattlEye rejects test-signing mode](https://www.battleye.com/support/faq/). [Riot Vanguard lists incompatible storage drivers](https://support.riotgames.com/en-us/riot/performance/van-incompatible-oem-driver). Neither vendor has evaluated this prototype as part of this lab. A Microsoft signature establishes trust for loading the driver. Game compatibility needs independent testing.

For a release, package the driver with an INF and catalog, enroll a publisher in Microsoft's hardware program, and plan for [Hardware Lab Kit testing and WHCP signing](https://learn.microsoft.com/windows-hardware/drivers/dashboard/driver-signing-offerings). Microsoft requires an [EV certificate associated with the dashboard account](https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/code-signing-reqs). Keep platform protections enabled during validation, including Secure Boot, [Memory Integrity](https://learn.microsoft.com/en-us/windows-hardware/drivers/driversecurity/implement-hvci-compatible-code) and DMA protection. Check the actual system disk path on physical machines with each supported game and driver release.

If a game rejects the driver, escalate the compatibility issue to its vendor. Removing a boot-critical mapper can make Windows unbootable. A lower-risk design for gaming PCs keeps Windows on ordinary NTFS and stores Linux in a sparse file. That design still needs reliable free-space accounting and a safe handoff between operating systems.
