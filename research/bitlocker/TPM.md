# Automatic Linux unlock on a disposable BitLocker disk

**Scope** — Each run uses one isolated Windows 11 VM, its own software TPM, custom virtual firmware trust and two mutually trusted Linux roots. Use only the [lab runner](lab.py). The guest code is unsuitable for a real PC or an existing BitLocker installation.

## Results

Five Linux boots opened BitLocker automatically after a single enrollment. Windows booted before and after the sequence without the external key drive and reported protection on. The [selected guest output](tpm-results.txt) includes the SHA-256 checksums of both persistent test files.

| Boot | Outcome |
| --- | --- |
| Independent policy signer | Secure Boot accepted the image. The credential service found no authorized signature and stopped before opening BitLocker. |
| A, generic kernel | Created A's file. |
| B, low-latency kernel | Created a different file in B. |
| A, low-latency kernel | Recovered A's file with the original checksum. |
| B, low-latency kernel | Recovered B's file with the original checksum. |
| A, previous generic kernel | Recovered A's file again. |
| Windows | Read all five handoffs in order, with Secure Boot enabled and BitLocker protection on. |

The signed boot images used two Ubuntu 6.8.0-31 kernel variants. Both roots used minimal Alpine 3.22.8 userspaces. The initial experiment ran the stages separately. The [two new end-to-end runs](shared-results.txt) each started with fresh media and finished with the Windows verification boot. The second added the shared capacity checks.

## One enrollment

The [baseline](README.md) creates a Windows TPM protector and a separate Windows-issued startup key. In the measured boot run, the runner first checks that Windows boots through its original TPM path with the key removed. It attaches the startup-key drive to Linux A once. In early startup, Linux encrypts the credential using [systemd-creds](https://www.freedesktop.org/software/systemd/man/latest/systemd-creds.html) and the guest TPM. The encrypted blob lives at `EFI/Unsplit/startup.cred` on the VM's EFI system partition. The lab verifies a byte-for-byte round trip, shuts down and unlinks the disposable startup-key image.

All further Linux boots use a signed Unified Kernel Image (UKI) on virtual boot media and the same Windows disk. The VM has no startup-key drive attached. The startup environment releases the credential into a private memory filesystem, advances the boot measurement, tests that another release is refused and passes the credential to cryptsetup. It removes the temporary file and unmounts the memory filesystem before mounting NTFS. No password, recovery key or plaintext startup credential belongs in a UKI.

## Two signing decisions

The firmware trusts a disposable Secure Boot certificate. A separate lab key signs expected measurements of approved kernels and their early startup files. Both kinds of signatures are issued outside the guest. An independent signing authority supplies a negative control that the firmware still accepts. This distinguishes a bootable image from a permitted unlock.

| Policy input | Purpose |
| --- | --- |
| PCR 7, 12 and 13, fixed at enrollment | Bind the credential to the tested Secure Boot policy and additional configuration and extension measurements. Changes may require recovery. |
| PCR 11, signed SHA-256 policy | Permit specific UKIs at the `enter-initrd` phase. Each authorized build carries its own signature so an approved kernel change can use the same sealed blob. |
| PCR 11 after `leave-initrd` | Check that the early-startup authorization no longer matches before opening the volume. |

[ukify](https://manpages.ubuntu.com/manpages/noble/man1/ukify.1.html) computes and signs expected measurements. [systemd-stub](https://manpages.ubuntu.com/manpages/noble/man7/systemd-stub.7.html) measures the boot image and passes the signature and public key to early userspace. The [guest script](tpm-boot) explicitly records the two [boot phases](https://www.freedesktop.org/software/systemd/man/latest/systemd-pcrphase.service.html). This minimal initramfs runs without a systemd service manager.

The tested systemd 255 build distinguishes the [TPM key modes](https://github.com/systemd/systemd/blob/v255/src/creds/creds.c). A preliminary trial with a random dummy credential and plain `tpm2` mode failed the late-release check. The runner uses `tpm2-with-public-key` and requires both a successful early release and a specific signature mismatch after the transition. Missing hardware, a missing blob, an unsuccessful boot or an arbitrary decryption error cannot satisfy the negative control. The diagnostic check is version-specific and fails closed if the wording changes.

## Reproduction

Follow the [baseline setup](README.md#reproduce-the-experiment) with the same six inputs. Add `--tpm` after `lab.py`. The extra requirements on Ubuntu 24.04 include systemd 255 with `systemd-creds`, `systemd-measure`, `systemd-pcrextend` and the TPM2 TSS libraries for ESYS, MU, SYS, RC and the device TCTI. The build expects the Ubuntu x86-64 library paths and sonames in [uki.sh](uki.sh). It uses only the VM's TPM. No host TPM access is needed.

The test prebuilds the alternate kernel for A and tests it after enrollment. It also boots the previous approved version again. This models an update and a fallback, with both signatures still valid. Real package manager hooks, signing after installation, revoking old builds and disaster recovery remain open.

## Security limits

* Anyone with the original plaintext startup key still has an independent path to the whole volume. Unlinking a virtual drive does not guarantee secure erasure. A product needs a controlled enrollment process, key rotation, verified independent recovery and a plan for lost devices.
* A successful boot releases the **whole Windows volume**. The lab deliberately mounts it writable. Linux root can access all Windows files and other roots, and Windows administrators can change Linux images. Closing the early phase does not revoke a live disk mapping.
* Boot measurements do not authenticate the mutable ext4 roots or establish who is at the keyboard. These minimal Alpine sessions run automatically as root. A real deployment would need a trusted login and recovery path, protection against unauthorized changes to the root images and a review of the entire boot chain.
* This VM uses a test certificate enrolled before Windows encryption. It cannot establish hardware TPM behavior, stock firmware trust, resistance to physical attacks, GRUB compatibility or safety across firmware and Secure Boot database updates. No anti-cheat or performance conclusions follow.
