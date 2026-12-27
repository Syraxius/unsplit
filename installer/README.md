# Earlier Windows planning preview

For the current Windows installer, ISO setup, migration and signed startup, see [Unsplit for Windows](iso/README.md). The guide below covers the older **Unsplit Preview** shortcut.

One Windows application handles the preview. It can prepare installation media, estimate space for Linux and inspect existing Unsplit images. **It cannot install Linux for native boot, migrate Linux, modify the boot manager, repair a filesystem or reclaim partitions.** Use a disposable Windows 11 x64 test PC. The planning tools work without Linux, Python, USB or a restart. The optional [isolated ISO installer](iso/README.md) requires WSL 2 and saves a VM disk only.

## Install or remove the application

1. Obtain `Unsplit-Setup.exe` and `SHA256SUMS` from the same preview. The installer is unsigned. Use a trusted checksum or build the source yourself. Do not bypass Windows security warnings. You can compare the files in PowerShell.

   ```powershell
   Get-FileHash .\Unsplit-Setup.exe -Algorithm SHA256
   Get-Content .\SHA256SUMS
   ```
2. Open Setup and choose **Install**. Windows Installer may request administrator approval. It installs the .NET Framework application, its license and a shortcut. Open **Unsplit Preview** from Start.
3. Choose **Try an example** to explore a synthetic PC. The example cannot download files or export data. **Start over** clears the current view.
4. For repair, rerun the same installer with `/repair`. For removal, use **Settings → Apps → Installed apps → Unsplit (Windows Preview) → Uninstall**. Existing images, previous trial boot entries and personal files remain. Setup never initiates a restart.

## Check this PC

The inventory scan queries Windows storage and encryption providers, power settings and the Secure Boot indication. It does not change Windows settings. Unknown values stay unconfirmed. The report covers the Windows system disk. The optional text summary can contain private storage details. Select a new filename when saving.

**Plan migration** lists Linux data partitions on that disk. If you trust the build, running the installed app as administrator allows an additional read of the first 4 KiB of each eligible Linux data partition. This uses a [read-only device handle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew). The scanner does not mount Linux or read files inside it.

For supported [ext4 superblocks](https://docs.kernel.org/filesystems/ext4/super.html), the app checks format, feature flags, clean state, bounds and metadata checksum. The estimate includes allocated blocks, the largest of 2 GiB, 10% or 4 KiB per used inode, and 8 GiB of headroom. Space shortfalls round up to whole GiB. This mirrors the source planner. A header cannot identify a distribution, detect all separate filesystems or replace an offline filesystem check. Other disks, LVM, Linux encryption, unsupported features and missing metadata can prevent an estimate.

The initial target is one UEFI/GPT disk, unencrypted Windows NTFS and a single Mint 22.3 Cinnamon ext4 root. Leave unsupported security settings intact. The Windows-only view cannot measure the installed kernel or initramfs. The EFI minimum warning is a lower bound. An offline check must measure actual payloads and reserve rollback space. Keep all original, WinRE and OEM partitions.

## Install from a Linux ISO

Select **Install from ISO**. Choose a trusted local ISO and enter the publisher’s SHA-256. Use the distribution’s wizard in a temporary virtualized environment. The preview saves a disk in Ubuntu and leaves the PC boot menu unchanged.

See the [Windows installation guide](iso/README.md) for native boot and the [qualification results](iso/RESULTS.md) for coverage.

## Prepare Mint

**New installation** compares your proposed Linux budget and ISO size with free space. This illustrative budget allocates no storage. **Mint ISO tools** also opens the downloader without scanning any disks.

Choose **Download ISO** and select a new local filename or **Verify ISO** to check your own file. The downloader contacts the [kernel.org mirror](https://mirrors.edge.kernel.org/linuxmint/stable/22.3/) only on request. A failed check never replaces an existing file. A partial file may remain after interruption. Leave it unused.

The Mint download and verification page accepts only the standard [Linux Mint 22.3 Cinnamon 64-bit ISO](https://linuxmint.com/edition.php?id=326). The app pins its length and SHA-256. The build maintainer checked the [checksum list](https://mirrors.edge.kernel.org/linuxmint/stable/22.3/sha256sum.txt) against its [signature](https://mirrors.edge.kernel.org/linuxmint/stable/22.3/sha256sum.txt.gpg) using the fingerprint in the [Linux Mint verification guide](https://linuxmint-installation-guide.readthedocs.io/en/latest/verify.html). The app compares the hash locally. It never executes the ISO.

## Inspect an existing trial

**Existing images** looks for previous trial directories on the Windows system drive and inspects up to 64 matching top-level folders. An active marker, unreadable image or unsupported header prevents export. Keep an unclosed session offline for diagnosis and leave its marker untouched.

For a recognized idle image, choose **Export verified copy**. Select a private NTFS backup drive outside synchronized folders. The copy may occupy the full logical image size plus 1 GiB of required free headroom. It includes private data, keys and credentials. Protect partial files too. The app hashes the source while copying and checks the flushed copy before assigning the final name. This backs up a single image. It excludes the boot configuration, Windows and the partition table. An independent full backup remains necessary before any future migration.

## Boot menu demo for developers

The Linux tools remain available from the source tree. On an x86-64 Debian or Ubuntu desktop with Python 3.12, install the optional dependencies. Run the demo as an ordinary user from the project root.

```sh
sudo apt install qemu-system-x86 qemu-system-gui ovmf grub-efi-amd64-bin grub-common fonts-dejavu-core librsvg2-bin mtools dosfstools e2fsprogs fdisk
python3 -IB installer/planner.py --boot-demo
```

The demo uses GRUB in a QEMU window with OVMF, 768 MiB RAM, disposable images and simulated destinations. No real operating system is started. See the [build procedure](../docs/RELEASE.md).
