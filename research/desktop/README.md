# Signed Ubuntu Desktop boot lab

This isolated exercise uses one synthetic NTFS disk, one persistent 32 GiB sparse ext4 root and separate removable virtual EFI media. There is no Windows installation or BitLocker in this fixture. The [encrypted multi-root test](../bitlocker/README.md) uses minimal Linux userspaces.

## Reproduce

Use a regular account with KVM access in a disposable x86-64 Ubuntu 24.04 lab. Allow four vCPUs, 6 GiB guest memory and room for an ISO, the expanded SquashFS layers and a sparse 44 GiB disk. Use private temporary storage. The runner creates a short-lived signing key and a new OVMF variable store. Never enroll its keys on a physical machine.

Obtain the [Ubuntu Desktop 24.04.4 amd64 ISO](https://releases.ubuntu.com/24.04/) from an authenticated Ubuntu source. Verify the signed checksum list. The runner also requires SHA-256 `3a4c9877b483ab46d7c3fbe165a0db275e1ae3cfe56a5657e5a47c2f99a99d1e`. The lab pins readable Ubuntu 6.8.0-31 generic and low-latency kernel files under `/boot`, with matching module trees including extra modules under `/lib/modules`. These historic kernels are fixtures. Use them only inside the networkless guests.

The test environment needs Python 3.12, QEMU, OVMF, SeaBIOS VGA ROMs, virt-firmware, OpenSSL, sbsigntool, systemd-boot-efi, systemd-ukify, BusyBox static, 7-Zip, mtools, dosfstools, ntfs-3g, cpio, e2fsprogs, tar and Zstandard.

```sh
python3 -Bu research/desktop/desktop.py /path/to/ubuntu-24.04.4-desktop-amd64.iso
```

## Checks

1. Sign systemd-boot and two unified kernel images. Select the default entry via [loader.conf](https://manpages.ubuntu.com/manpages/noble/man5/loader.conf.5.html). Require the expected running kernel and the Secure Boot flag in each guest.
2. Copy the ISO's minimal and standard filesystem layers into ext4 in the disposable VM. Install matching modules and configure a temporary, unprivileged GNOME autologin. This is a lab deployment of the live image. It bypasses the interactive Ubuntu installer.
3. Detach installation drives. Boot the same root with the main, fallback and main entries. Require the GNOME Shell D-Bus owner, both application processes and a stable hash of a random 1 MiB home file. The [qualification kit](../../qualification/README.md) also verifies a separate 32 MiB sample. The initial session must match the writer and both subsequent sessions must differ from the original.
4. On every desktop shutdown, return to the [shutdown environment](https://systemd.io/INITRD_INTERFACE/), check ext4 offline, detach the loop device and probe NTFS. The probe checks mountability. It provides less coverage than a Windows filesystem check.

The lab signs the executable boot components. Its menu configuration is mutable. The lab checks the selected kernel and underlying test disk on each boot. A production design would also need authenticated enrollment, boot choices, rollback protection and a way to recover after a failed update.

See the [selected observations](results.txt). These tests do not evaluate an interactive menu choice, usability, updates, stock firmware, GPU support or production authentication. The networkless test masks the Snap daemon and socket to keep unrelated software refreshes out of the shutdown path. Optional directory-service dependencies from the live system may report failures on the serial console. Only the end-to-end checks above enter the result.
