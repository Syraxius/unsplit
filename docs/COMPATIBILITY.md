# Compatibility and evidence

For the current native installer, see [requirements and limits](../installer/iso/README.md#requirements-and-limits). Checks of the package, user interface and emulated UEFI startup do not establish physical Windows compatibility. The hardware observations below describe earlier, separately prepared builds.

## Alpha 32

| Path | Scope |
| --- | --- |
| Native Windows installer | Windows 11 x64. Setup, repair and removal target the management app. See [release checks](RELEASE.md). |
| Linux from ISO | Offline x86-64 installer with a [supported root layout](../installer/iso/README.md#requirements-and-limits). Some distributions require different setup choices. |
| Existing Linux | Copies eligible partitions. Physical resizing, deletion and WinRE relocation are outside this installer. |
| Secure Boot | Requires a reviewed signed profile and local key approval. Keep Windows Boot Manager available. |
| Hibernation or Fast Startup | One-time boot via Windows Restart, with checks before writes. |
| Device encryption | Opt-in [experimental path](BOOT-SAFETY.md#experimental-device-encryption). Windows Home system-drive verification remains open. |

An [Alpha 32 development build](https://github.com/Syraxius/unsplit/actions/runs/52114358677) passed the hosted Windows lifecycle tests, including cancellation, upgrade from an inert MSI fixture, repair and removal. In a separate local KVM rehearsal, Debian 13.8 reached login, an ext4 partition snapshot converted without changing the input, and three boots passed shutdown and offline checks. The OVMF Secure Boot test accepted the approved signed image and refused the unsigned and unapproved images.

The [qualification kit](../qualification/RELEASE.md) requires results for the exact installer. No game, anti-cheat product, GPU configuration or family of computers has blanket compatibility approval.

## Earlier builds

On one GU604VI, a migrated Mint installation booted from Windows storage. A later signed preview with Secure Boot enabled loaded a Canonical-signed NVIDIA driver. These observations describe individual owner tests. They cannot qualify another build or PC.

| Fixture | Observed | Limits |
|---|---|---|
| [Windows app](../installer/README.md) | WinForms under Mono, example and media checks, verified synthetic image export and MSI install, repair and removal under Wine. Ext4 counters checked against e2fsprogs. | Pending native Windows installation, storage inventory and UAC behavior. Cannot install Linux, write a bootloader or reclaim space. |
| [Mint ISO on NTFS](RELEASE.md#optional-mint-live-boot) | In QEMU a single virtual NVMe disk with a GRUB EFI partition and the verified 22.3 Cinnamon ISO on NTFS reached the live desktop. No USB, optical drive or network attached. | Synthetic disk, live session only. No Windows installation, persistent root, BitLocker or Secure Boot in this test. |
| [Boot menu demo](../installer/README.md#boot-menu-demo-for-developers) | Graphical GRUB under QEMU and OVMF. Windows, Mint, original and advanced Mint, settings and an external device | Simulated destinations. No OS or physical firmware compatibility claim |
| [GU604VI trial 11M](../diagnostic/results.txt) | Windows 11 host volume, Mint 22.3, 128 GiB image, Linux 7.0.0-44, GRUB, clean offline ext4 check, zero link-count warnings in this run | One machine. Unencrypted Windows and Secure Boot off. Legacy copy lacks baseline. Time adjustment and two container failures remain. One earlier shutdown stop needs investigation |
| [Removable boot check 01](../diagnostic/results.txt) | ASUS GU604VI, Secure Boot off, kernel 7.0.0-44-generic, nine checks passed. Existing Mint and Windows installations subsequently started | One owner-run USB trial. The diagnostic exercised driver loading and disk discovery only |
| [RAM storage check 02](../diagnostic/results.txt) | The NTFS3 image returned 32,736 KiB after a 32 MiB write, deletion and TRIM on both the GU604VI and QEMU. The installed Mint test with ntfs-3g returned zero | Temporary filesystems only. Mint and the USB diagnostic used different environments and drivers. No persistent Windows storage tested |
| [Journal reservation](../diagnostic/cycles.csv) | In 300 QEMU cycles the sparse journal consumed an additional 16,740,352 bytes before reaching a plateau. Reserving the journal restored the same free space each cycle | Disposable 256 MiB NTFS volumes. Each sample crossed one clean VM shutdown. No interruption or Windows write testing |
| [USB persistence check 03](../diagnostic/results.txt) | On the GU604VI and in QEMU, the second boot verified every byte of the 32 MiB sample. Deletion and TRIM restored the initial 243,804 KiB free. The original Mint installation then booted | One owner-run trial on USB. The offline check flagged future timestamps, reproduced with an advanced virtual clock. No Windows handoff or power-loss test |
| [Alpine USB boot 04](../diagnostic/results.txt) | The GU604VI and QEMU each booted Alpine twice. The second boot verified the 32 MiB sample read-only. Back in Mint, both ext4 checks passed without clock warnings and the full sample checksum matched | Custom PID 1, read-only root, separate home and a laptop-specific clock correction. Only QEMU measured whole-drive changes and tested four refusals. No desktop or Windows volume |
| [Ubuntu desktop test 05](../diagnostic/README.md#ubuntu-desktop-test-05) | QEMU and GU604VI displayed a saved 32 MiB wallpaper across two boots. The laptop used the timer. Mint verified the full checksum offline | Physical keys did not register. Second graphical verification observed, second text result unavailable |
| [Shared space test 06](../diagnostic/README.md#shared-space-test-06) | QEMU exercised AT and USB input, a timer fallback, two competing writes, a 40 MiB reserve, retry and full space return | GU604VI pending. Linux performs both writes to a disposable image on USB. The guard covers only the test writer |
| [Original M1–M5](../windows/native/README.md) | Windows 11 and Alpine on one shifted virtual disk | Test driver and private checkpoint harness |
| [Conventional Windows path](../research/bitlocker/shared-results.txt) | Windows 11 Enterprise LTSC Evaluation in Audit Mode, OVMF Secure Boot, emulated TPM, BitLocker and five successful Linux handoffs per run | Disposable trust database and credentials, no physical TPM or normal consumer setup |
| [Protected one-time boot](BOOT-SAFETY.md) | Four Windows 11 → Debian 13 → Windows cycles with encrypted storage, signed GRUB, a signed Linux boot image and a software TPM. Windows hibernation and Fast Startup stayed enabled. | Trusted guest build only. The public installer cannot provision this profile. Physical TPM, recovery and update behavior still need testing. |
| [Linux on encrypted NTFS](../research/bitlocker/TPM.md) | Alpine 3.22.8 roots with Ubuntu 6.8.0-31 generic and low-latency kernels, authorized change and return, separate denial case | Two fixed installations, prebuilt signed images and no package upgrades |
| [Pressure test](../pressure-results.txt) | Ext4 exhaustion, margin, checksums, discard and recovery | Linux NTFS3 only, no encryption or power cut |
| [Ubuntu Desktop](../research/desktop/README.md) | Ubuntu 24.04.4 GNOME and Calculator, main → fallback → main, same user file and offline checks | Synthetic unencrypted NTFS, no Windows or TPM |
| [Desktop bridge](../research/bridge/README.md) | Mint 22.3 and Ubuntu 24.04.4 in one encrypted VM, eleven checked desktop boots and [Windows return checks](../research/bridge/results.txt) | Synthetic source, private virtual firmware, pending production key recovery |
| [Manager](MANAGER.md) | PowerShell collector with simulated inputs, synthetic GPT and NTFS extension and verified restore | No live-disk changes, Windows GUI unverified, real WinRE and OEM recovery untested |
| [Independent lab kit](../qualification/README.md) | Local kit test and a verified 32 MiB sample across three Ubuntu VM sessions | No hardware reports yet |

Hardware candidates must preserve standard Windows security settings. Test only with documented, permitted configurations and record any game or third-party refusal. A successful Windows boot gives no assurance about individual applications.

A qualifying report must identify the candidate digest and reviewer, test conditions, result counts, recovery outcomes and known limitations. Never include secrets or unique hardware identifiers. Review the [full release criteria](../ROADMAP.md) before recommending any machine.
