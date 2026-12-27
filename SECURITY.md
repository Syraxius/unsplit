# Security and data safety

The [native Windows installer](installer/iso/README.md) can create Linux images, add EFI files and change boot selections. Only boot a trusted, independently verified distribution. Linux has direct hardware access after restart. Use disposable hardware with a verified backup and keep Windows Boot Manager accessible. Never remove a session marker to bypass an interrupted shutdown. Preserve it for offline checks. If temporary setup files remain after conversion, protect them like the original installation.

Keep each signed startup profile private. Use the independently verified builder digest before approving the public certificate locally. Never share a recovery password, approval code, startup key or TPM credential. The [signed startup guide](docs/BOOT-SAFETY.md#signed-startup) describes the trust boundaries and recovery options.

The older [Windows planning preview](installer/README.md) is unsigned. Review the code or verify the installer against a trusted build. Use a disposable Windows test PC. Storage inspection is read-only. The app can create private summaries, download a Mint ISO at your request, and export a full Mint image. Keep all image copies and partial exports protected. They can contain credentials and private keys. A matching copy checksum cannot establish filesystem health.

No release supports migrating personal data. Run storage experiments in isolated virtual machines with disposable keys, blank virtual disks and no network or host shares. Never run the guest scripts on the host, point them at existing data, or import lab certificates into physical firmware.

One trusted owner controls Windows and every Linux installation. The Linux startup environment can unlock the full Windows volume. A Linux administrator can read or modify Windows and sibling roots. A Windows administrator can modify Linux. Mutable root images, untrusted peripherals, compromised administrators and a stolen machine require further protections. Test credentials and autologin are for the disposable lab only.

## Release trust

Use [published releases](https://github.com/Syraxius/unsplit/releases) and follow the [attestation and recovery instructions](docs/ALPHA.md). The Windows installer has no Authenticode certificate. GitHub attests the build origin. Reports from a previous build cannot qualify new bytes. Treat issue attachments and unreviewed workflow artifacts as untrusted.

## Reporting a problem

Use [private vulnerability reporting](https://github.com/Syraxius/unsplit/security/advisories/new) for sensitive findings. If unavailable, contact the maintainer through a verified private channel listed on [the project owner's profile](https://github.com/syraxius). If there is no private channel, request one without disclosing the issue. Never post secrets, disk images, firmware stores, TPM data, serial numbers, recovery information, personal files or raw VM logs.

Include the affected revision, lab variant, expected and observed behavior, and a minimal reproduction using dummy data. For data loss, unexpected unlock or writes to an unintended device, immediately stop testing. Preserve the fixture privately and avoid repair or cleanup until the evidence is reviewed. Block affected releases until a maintainer can reproduce the issue, test the fix and publish recovery guidance. Rotate exposed credentials through the relevant platform's supported recovery process.
