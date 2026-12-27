# Unsplit · Dual boot Windows and Linux with unified storage

**Game on Windows. Work on Linux. Boot both natively with unified storage.**

Your SSD has 230 GB free, but Windows has only 30 GB of it. A 100 GB game won’t fit.

Linux can hit the same wall when you try to download a 210 GB large language model (LLM). With 200 GB free on Linux, you’re 10 GB short even though Windows has 30 GB to spare.

Unsplit lets both systems draw from the same free space, so you can stop guessing how much storage each OS will need.

![Without Unsplit, a wall separates Windows with 30 GB free from Linux with 200 GB free. A 100 GB Windows game is stuck outside. With Unsplit the wall is gone and the game fits in the 230 GB of shared space.](docs/unified-storage.png)

The example shows usable space before installing the game, after [storage reserves](#how-shared-free-space-works).

**Alpha 32** · [Release notes and recovery](docs/ALPHA.md) · [GitHub pre-releases](https://github.com/Syraxius/unsplit/releases) · [Help test on a spare PC](qualification/RELEASE.md)

Only use a published installer on backed-up test hardware. If the releases page is empty, qualification is still underway. The Windows app is unsigned. Check GitHub build provenance before running it.

### When shared storage helps

- **Gaming and AI research.** Finish a game, uninstall it in Windows, then use the freed space for model weights or training checkpoints the next time you boot Linux.
- **Video editing.** Make room for a large export on Windows without shrinking your Linux partition.
- **Multiple Linux distributions.** Keep a daily desktop alongside a separate development environment. Each installation grows as you add files.

New installations and migrations use shared storage by default. Migrating leaves the original Linux partition intact. Its space stays separate until you reclaim it.

[How it works](#how-to-install-linux-alongside-windows-11) · [Requirements](installer/iso/README.md#requirements-and-limits) · [Build Unsplit](installer/iso/README.md#build-and-verify-locally) · [Benchmarks](#storage-benchmarks-and-boot-results)

## How to install Linux alongside Windows 11

Install Linux from an ISO or [migrate an existing Linux partition](installer/iso/README.md#migrate-existing-linux). The three steps below apply to persistent menus. [Check your startup options](docs/BOOT-SAFETY.md#startup-options) before installation.

1. **Install.** Use your distribution’s setup wizard or copy your existing installation.
2. **Verify.** Boot Linux once on this PC. Sign in and check that it works.
3. **Activate.** Add Linux to your boot menu to run it natively on this PC.

![Unsplit for Windows showing the ISO and migration options.](docs/unsplit-iso.png)

## Is Unsplit right for your PC?

| Question | Answer |
| --- | --- |
| Do I need WSL? | **During setup, yes.** The Windows app uses Ubuntu on WSL 2 to install and prepare Linux. At native boot, your Linux kernel runs directly on the PC. Windows and WSL stay offline. |
| Can I install multiple Linux distributions? | Yes. Up to 16 native images can live on the same Windows drive, subject to free space on C: and the EFI partition. |
| Can Linux use all the free space on C:? | Linux adjusts to available space at each native boot. It leaves 42 GiB for Windows, plus filesystem overhead. Each Linux image can grow to 1 TiB. |
| Can I share a single copy of my models? | Deduplication is planned. The goal is to store identical content once across operating systems. Research is underway. Today each copy takes space. |
| Will games and GPU tools work? | Windows uses Windows Boot Manager and your existing drivers. Linux games that support your distribution and drivers should generally work. We haven’t verified game compatibility, anti-cheat, frame rates or AI throughput. |

**Before you start**, use a backed-up Windows 11 x64 test PC. The Windows setup executable is unsigned. Unsplit leaves your security and power settings unchanged.

| Your Windows setup | How you start Linux |
| --- | --- |
| Secure Boot enabled | Import a [reviewed profile](docs/BOOT-SAFETY.md#signed-startup) for this installation and approve its key locally. Preparing the profile requires a separate trusted Linux builder. |
| Unencrypted NTFS with hibernation off | Try Linux once. After a clean return you can make the menu permanent. |
| Hibernation or Fast Startup enabled | Keep Windows first. Request a one-time boot in Unsplit and choose Restart in Windows for each session. |
| [BitLocker or Device Encryption](docs/BOOT-SAFETY.md#experimental-device-encryption) | Experimental signed one-time boot on qualifying TPM systems. Linux administrators can access all of C:. An encrypted Windows Home system drive still needs testing. |

See [Unsplit for Windows](installer/iso/README.md) for setup and local builds.

## How shared free space works

Unsplit’s shared-storage technology keeps each Linux filesystem in a sparse ext4 image on Windows NTFS. A sparse image can advertise a large capacity while occupying only the blocks written to it. At startup, Linux accounts for free space on both filesystems and leaves a reserve for Windows. Trimming unused blocks returns space to the pool.

![Windows and Linux boot separately and draw from the same NTFS storage.](docs/storage.svg)

The [shared-storage tests](research/bitlocker/README.md) used two Linux roots on one encrypted volume. The Windows installer uses the same capacity logic as the [paired Mint build](installer/MIGRATION.md) on supported unencrypted drives. The 32 GiB default is for setup. Native storage grows on first boot without preallocating the full space. Unsplit clears its temporary setup files after verifying the native copy. A migration leaves the original partition intact, so that space stays separate.

## Storage benchmarks and boot results

**Near-baseline sequential I/O in a controlled test.** An Unsplit-style ext4 image on NTFS reached **98.7% of plain ext4 write throughput** and **94.4% of read throughput** on the same emulated NVMe setup.

| 512 MiB sequential transfer | Plain ext4 | ext4 on NTFS |
| --- | ---: | ---: |
| Write, including flush | 1,348 MiB/s | 1,330 MiB/s |
| Read, after clearing caches | 2,048 MiB/s | 1,933 MiB/s |

Medians of four runs per layout with 1 MiB blocks. Physical SSD performance, random I/O and application workloads may differ. [Read the method and results](installer/iso/RESULTS.md#sequential-io) or [run the benchmark](installer/iso/io_lab.py).

| Test | Result |
| --- | --- |
| [Native boot selection](installer/iso/RESULTS.md#native-boot-selection) | A Debian ISO installation and an offline partition copy each completed three UEFI boots in emulation. Both grew from 16 to 69 GiB. All six shutdowns passed offline checks. |
| [Shared capacity](research/bitlocker/shared-results.txt) | Two 80 GiB logical Linux roots used one 80 GiB disk. Trimming returned 99.7% of the NTFS space consumed by a 32 MiB write. |
| [Low-space protection](research/bridge/pressure.txt) | At zero available space inside ext4, NTFS retained 261,776 KiB and both test files passed integrity checks. |
| [Hardware trials](installer/iso/RESULTS.md#earlier-live-image-tests) | Nine desktop variants reached login or setup and returned to Windows on one ASUS laptop. One needed a retry. External display support varied. |
| [Linux Mint migration](diagnostic/results.txt) | Mint 22.3 booted from a writable 128 GiB ext4 image on NTFS. The offline check passed after restart. |

[Architecture](docs/WHITEPAPER.md) · [Compatibility](docs/COMPATIBILITY.md) · [Storage research and reproduction steps](docs/BACKGROUND.md) · [Roadmap](ROADMAP.md) · [Release notes](CHANGELOG.md)

Created by [@syraxius](https://github.com/syraxius) · [MIT license](LICENSE) · [Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · **v0.1.0-alpha.32**
