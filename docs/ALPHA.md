# Unsplit v0.1.0-alpha.32

Install Linux from an ISO or migrate an existing Linux partition into a sparse image on Windows 11. Boot Linux directly on your hardware. Keep Windows Boot Manager available.

The Windows app detects previously paired Mint installations and provides a graphical GRUB menu, one-time startup and separate activation. The new release pipeline builds the native installer and records the origin of its components.

## Before you install

- Use a spare Windows 11 x64 PC with a verified backup. Check the [setup requirements](../installer/iso/README.md#requirements-and-limits) and [startup options](BOOT-SAFETY.md#startup-options).
- Download the installer only from a published GitHub pre-release. The EXE lacks an Authenticode signature. Windows can show **Unknown publisher**. Verify the build with GitHub CLI before running it.

~~~powershell
gh attestation verify .\Unsplit-Setup.exe --repo Syraxius/unsplit --signer-workflow Syraxius/unsplit/.github/workflows/check.yml --source-ref refs/heads/main --deny-self-hosted-runners
Get-FileHash .\Unsplit-Setup.exe -Algorithm SHA256
~~~

Compare the commit and installer hash with this release. A mismatch or missing attestation means stop. The release includes a SHA-256 list, an SPDX inventory, notices, the matching Unsplit source ZIP and a Debian source archive.

## Limits

This alpha targets one Windows 11 hardware configuration plus a disposable boot lab. The lab exercises migration from an offline ext4 snapshot. The Windows partition reader still needs a physical trial.

Setup requires Ubuntu on WSL 2 with hardware virtualization. Linux runs natively after restart. The installer leaves existing partitions in place. The original partition continues to occupy its own space. Linux keeps 42 GiB for Windows plus filesystem overhead and adjusts its usable capacity at startup.

Secure Boot requires a separately reviewed, machine-specific [signed profile](BOOT-SAFETY.md#signed-startup) and local approval. No private profiles, credentials or keys are included. Hibernation and Fast Startup require one-time startup through Windows Restart. [Encrypted startup](BOOT-SAFETY.md#experimental-device-encryption) is experimental and opt-in. Physical Windows Home system-drive unlock remains unverified. A Linux administrator can access the entire Windows volume.

## Recovery

If Linux fails to start, select **Windows Boot Manager** directly in the firmware boot menu. For a shutdown STOP, keep AC connected, record only the step and exit code, wait for power-off and return through Windows Boot Manager. Preserve the image and any session marker. Avoid forced restarts, manual marker deletion, repairs and further Linux boots until the offline checks are reviewed. Keep recovery keys and logs private. See [security guidance](../SECURITY.md).

Use **Boot menu → Advanced** to remove Unsplit startup while keeping Linux images. Verify direct Windows boot before removing the app. Reopen the same installer to repair or remove the Windows app, or use **Settings → Apps → Installed apps → Unsplit**. App removal preserves Linux installations and boot entries. Deleting a managed OS is a separate, irreversible action.

Created by [syraxius](https://github.com/syraxius) · MIT for Unsplit source. Bundled components keep their own licenses.
