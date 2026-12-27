# One BitLocker volume, two Linux roots

**Disposable QEMU research only.** This experiment is separate from the v0.1.0-alpha.1 installer. It uses a conventional Windows disk layout, Windows Boot Manager and the Windows storage drivers supplied with the OS. It creates no Windows disk filter and makes no changes to host boot entries or host TPM state. Never run the guest scripts or boot the generated media on a physical computer.

The original tests use a removable startup key for each Linux boot. The [measured boot experiment](TPM.md) uses that key once to enroll a TPM-protected credential and then removes the key drive. The [system drive rehearsal](#encrypted-windows-system-drive) pairs Mint with a disposable numerical protector on the Windows boot disk.

## Encrypted Windows system drive

[system_trial.py](system_trial.py) creates a new Windows 11 Enterprise LTSC evaluation guest. It uses an isolated 68 GiB GPT disk, OVMF Secure Boot, a private signing certificate and a software TPM. All passwords are synthetic. The runner accepts only pinned installation media and public boot binaries. It never needs a real recovery key, Microsoft account or physical drive.

Use a private, short working directory on a KVM builder with at least 60 GiB free. Start with the [Home guest dependencies](#windows-home-and-mint-desktop) and add Mono with the .NET 4.7.2 API, a static C toolchain and Tesseract with English data. The SHA-256 pins are in `lab.py`, `home.py`, `protected_lab.py` and `owner_lab.py`. Use your own licensed media. Keep the working directory private and discard it after an interrupted run.

~~~sh
umask 077
python3 -B research/bitlocker/system_trial.py "$enterprise_iso" "$mint_iso" "$shim" "$manager"
~~~

1. Windows enables used-space XTS encryption and keeps its TPM protector. The guest creates one Windows recovery password and two successive test protectors. Only the disposable lab transfers the new test values through temporary virtual media. The Windows recovery password never goes to Linux.
2. The [guest adapter](SystemTrial.cs) calls the installer inventory, protection checks, verified EFI staging and one-time boot functions. It targets a synthetic three-partition disk. The real ASUS installer retains its own machine and layout checks.
3. The signed shim, GRUB and unified kernel image start Mint. The test drives the local pairing prompt after echo is disabled. It installs Mint 22.3 Cinnamon in a 15 GiB ext4 image on encrypted `C:`, opens Calculator and checks a user file across restarts. The next boot uses only the virtual TPM. Each successful boot checks ext4, closes the NTFS mount and releases the encrypted volume.
4. Stage a separately signed replacement and pair the second password while the first still works. Repeat the desktop check before retiring the first protector. The installer must reject an absent protector. Replaying the obsolete EFI selection must fail during read-only unlock with an unchanged full-disk SHA-256. Repeat for the second build before removing its files.
5. Start a snapshot with a new virtual TPM. Match the first eight characters of the Windows recovery key ID on the pre-input screen. Use the spare password on that snapshot only. Require a Windows boot, active protection and a clean scan. Return to the original virtual TPM for installer cleanup. Remove only the two verified EFI directories and transient boot entries, preserve the Linux image, then check Windows again.

The replacement changes the signed boot image, TPM policy and protector while keeping the same Mint kernel. The lab tests the Windows installer components through an adapter, scripted guest shutdown and test firmware trust. Retail Home activation, physical firmware updates, production key management and OS version upgrades remain separate checks.

## Windows data volume round trip

This smaller test uses a new data disk. Run only in an isolated lab. Keep the Windows test key, virtual TPM, disk images and logs private. Never use a system disk or a personal startup key or recovery password.

1. As an ordinary user, run `bash research/bitlocker/make-fixture.sh fixture` from the repository root. It builds a fresh GPT disk, a single NTFS partition and an ext4 image using ordinary files. The three lines in `fixture/info` identify the VHDX by SHA-256, disk GUID and partition GUID.
2. In disposable Windows, check the digest and attach only this VHDX without a drive letter. Require a file-backed virtual disk matching the GUIDs, 512 MiB capacity and one 510 MiB Basic partition starting at 1 MiB. Verify its label against the VHDX basename. Reject a boot or system volume. Bind Windows operations to that volume's exact device path.
3. Use Windows BitLocker to protect only that blank data volume with a new standalone external key. The Windows 11 Home run used `Win32_EncryptableVolume`, `PrepareVolume`, [ProtectKeyWithExternalKey](https://learn.microsoft.com/en-us/windows/win32/secprov/protectkeywithexternalkey-win32-encryptablevolume), `SaveExternalKeyToFile` into a new administrator-only folder, then XTS-AES 128 used-space encryption. Require 100% conversion and active protection. Detach the VHDX. Transfer the encrypted file and its test-only BEK privately to the [isolated builder](../../docs/BOOT-SAFETY.md#reproducing-the-isolated-tests). Use a private directory and keep the BEK readable only by the builder account.
4. Use the pinned Debian shim and graphical GRUB modules from the [protected kit](../../docs/BOOT-SAFETY.md#building-the-protected-qualification-kit). Supply the matching Debian kernel and modules, with cryptsetup and qemu-img installed. The test starts a missing-key boot, enrolls the test key, tries a replacement TPM and finally restarts with the original TPM alone.

~~~sh
umask 077
qemu-img convert -f vhdx -O raw encrypted.vhdx encrypted.raw
python3 -B research/bitlocker/roundtrip.py lab "$(tail -1 fixture/info)" \
    --kernel "$kernel" --shim "$shim" --encrypted encrypted.raw --key fixture.bek
~~~

5. A separate run can use a fresh output directory and `--efi-runtime` to require signed modules and a read-only EFI variable mount. All firmware and TPM state belong to the guest. The test never adds an EFI entry to the builder.
6. For the Windows return check, verify the printed SHA-256 of `lab/return.vhdx` and repeat the disk and partition identity checks. Keep the initial disk detached. Require the returned volume to be locked, unlock with the test key, then verify NTFS, the label and active protection. Both `UNSPLIT-DISPOSABLE.txt` and `linux-return.txt` must contain the original partition GUID. Require a clean Windows NTFS scan. Detach the test disk and discard all test keys, images and guest state.

### Signed Mint storage rehearsal

Use a **new disposable data volume** from steps 1 to 3 above. This test uses the [signed Mint builder](../../installer/iso/mint_secure.py), the same Ubuntu kernel and the same Windows session checks as the paired ASUS build. Use an offline, trusted copy of the paired base and approved Ubuntu packages. The Windows GUID below belongs to the 510 MiB test partition. Generate a new ESP GUID and an eight-digit hexadecimal FAT serial for the virtual USB.

~~~sh
umask 077
part=$(tail -1 fixture/info)
esp=$(cat /proc/sys/kernel/random/uuid)
serial=$(cut -c1-8 /proc/sys/kernel/random/uuid)
qemu-img convert -f vhdx -O raw encrypted.vhdx encrypted.raw
python3 -B installer/iso/mint_secure.py "$base" "$base_sha256" "$esp" "$part" \
    "$shim" "$manager" "$module_der" "$module_sha256" "$kit" \
    --session-modules "$verified_modules_deb" --storage-modules "$ubuntu_kernel_modules_deb" \
    --startup-volume "${serial:0:4}-${serial:4:4}"
~~~

Verify the catalog, firmware binaries and public certificates against the trusted build. Use the independently checked SHA-256 of the catalog in the next command. Use a short path for the private working directory.

~~~sh
python3 -B research/bitlocker/mint_roundtrip.py lab "$part" "$kit" "$verified_catalog_sha256" \
    --encrypted encrypted.raw --key fixture.bek
~~~

The harness creates a six-partition virtual disk and re-signs a lab image with a disposable key. It keeps the Secure Boot, lockdown, partition, TPM and NTFS checks. It substitutes virtual hardware identification, a synthetic Windows request and a 96 MiB ext4 fixture for the desktop. The installed system's shutdown script must detach that image, close the mapping, mark the physical partition read-only and print the exact expected receipt.

The disk remains writable during refusal tests. The harness compares the whole disk before and after each refusal. It checks for a missing USB, a changed request, a missing or partially published credential on a later boot and a different TPM. It then checks a second write with the original TPM and the USB removed. Complete step 6 above with the returned VHDX. Destroy the private test directory afterward.

### Pairing without a startup USB

The question is whether a [numerical BitLocker protector](https://learn.microsoft.com/en-us/windows/win32/secprov/protectkeywithnumericalpassword-win32-encryptablevolume) can replace the separate startup key for a signed Mint storage test. This does **not** enable Windows Home system-drive support. Never supply a real recovery key. Only the signed virtual guest has the input prompt.

1. Create another new disk with steps 1 and 2 above. In step 3, have Windows generate a single numerical password for that disposable data volume in place of the external protector. Check that the only protector is type 3. Require XTS-AES 128, 100% conversion and active protection. Keep the synthetic password in a private file called `lab-pass` with eight six-digit groups separated by hyphens, without a trailing newline. Keep all files outside the source tree. Never put the value in a command, environment variable or log.
2. Detach the VHDX. Copy it and the private test file to an isolated Linux builder with KVM, a C compiler and static libc. Start with a verified, protected Mint kit built for **a different partition**. The harness checks its catalog and replaces the disk pairing, build identity, signing keys and policy for the guest. The lab changes are never applied to the original kit.

~~~sh
umask 077
ulimit -c 0
qemu-img convert -f vhdx -O raw encrypted.vhdx encrypted.raw
python3 -B research/bitlocker/mint_roundtrip.py lab "$(tail -1 fixture/info)" \
    "$kit" "$verified_catalog_sha256" --encrypted encrypted.raw --test-password lab-pass
~~~

3. Complete the Windows return check in step 6 using the original disposable numerical password. Remove the test password, virtual disks, boot files, logs and virtual TPM state after the test.

The guest checks the virtual NVMe, model, partition and size before prompting. The local test runner sends keystrokes through a private virtual keyboard after echo is disabled. The prompt requires explicit pairing, masks input on the guest console and writes the formatted value to a non-swappable memory filesystem. The existing measured boot code verifies a TPM-bound credential in RAM. It publishes the sealed credential only after the offline checks and synthetic request pass. A later boot uses only the virtual TPM.

Cancellation, an incorrect password, a changed request, a missing or incomplete credential and a different TPM must leave the entire virtual disk unchanged. Successful boots must close both filesystems and return the matching receipt. The harness checks the serial output and successful disk images for the literal test password with and without separators. These checks cannot establish that all memory copies have been erased.

**Security trade-off.** A recovery password grants access to the entire Windows volume. Revoking a separate Linux startup protector leaves Windows recovery intact. Reusing the recovery password couples those two operations. Deleting a sealed file cannot invalidate other copies. A release would need an independent review of the input path, recovery, rotation, revocation and uninstall on Home before using this design.

### Windows Home and Mint desktop

[home.py](home.py) tests recovery password rotation, re-pairing and removal on a **disposable BitLocker data volume**. Linux runs on an ext4 image inside that volume. The Windows system disk is a separate guest disk. No host storage device, TPM, firmware settings, network connection, account or recovery password is an input.

Run only as an unprivileged user on an isolated KVM builder with at least 60 GiB of free space for temporary files. Use the dependencies for the [protected kit](../../docs/BOOT-SAFETY.md#building-the-protected-kit), Python 3.11 or later, the matching graphical GRUB modules, swtpm, qemu-img, wimlib, 7-Zip, squashfs-tools, NTFS-3G, mtools and virt-fw-vars. Supply your own licensed media. The three SHA-256 pins are in [home.py](home.py) and [protected_lab.py](../../installer/iso/protected_lab.py).

~~~sh
python3 -B research/bitlocker/home.py /path/to/Windows11-24H2-en-us-x64.esd \
    /path/to/linuxmint-22.3-cinnamon-64bit.iso /path/to/shimx64.efi.signed
~~~

The runner deploys the pinned Home image in Audit Mode. All test protectors, synthetic passwords, virtual USB files and signing material are private and temporary. Never run the guest PowerShell templates on your PC. Discard the entire work directory after an interrupted run.

1. Check Secure Boot, the virtual TPM and the Windows edition. Home rejected manual TPM protector creation on the operating system volume with `0x8031005A`. The control stops on a different outcome. [Automatic Device Encryption](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/oem-bitlocker) follows a different path at Windows setup and account sign-in.
2. Let Windows protect a new 21 GiB data volume in a 22 GiB VHDX. Check the disk, partition, volume label and disposable marker before writing. Transfer the entire GPT between guests with a byte comparison after conversion. Only one guest runs at a time.
3. Boot a signed Mint 22.3 kernel with a fresh virtual TPM pairing. Copy the Cinnamon desktop from the ISO to a 15 GiB ext4 image. Open Calculator and write a file as an ordinary user. Check ext4 during shutdown. On the next boot require a TPM unlock and read the saved file.
4. Check the NTFS volume and desktop receipt in Windows. Add a second password. Start a fresh Windows session with the replacement password and both protector IDs. Require a successful unlock, the exact protector set and a matching replacement before retiring the old ID. Authorize one new signed slot. Require the old slot to fail before any disk write. Re-pair and boot twice with the same desktop and user file.
5. Repeat the rotation with a third password reserved for Windows. Verify the second slot also fails with an unchanged disk. Remove the two matched EFI directories and test fallback files. Start Windows again with the surviving password and require an intact image, matching receipt, active protection and a clean NTFS scan.

This test uses a disposable trust key, a test login and a test shutdown service. Its Windows check covers the data volume and the image file. It does not verify Windows recovery from an encrypted system drive, OEM firmware or the Windows installer end to end.

## Removable key baseline

Windows 11 booted through its TPM before and after four Linux boots. Two different Ubuntu kernel builds started separate Alpine roots from sparse ext4 images inside encrypted `C:\Unsplit`. Each recovered its own test file on a second boot. Windows saw the four handoffs in order, and a read-only CHKDSK found no errors on the first disk. See the [recorded results](results.txt) and [test runner](lab.py).

| Boot | Credential | Expected result |
| --- | --- | --- |
| Windows | Virtual TPM, startup key detached | Secure Boot and BitLocker protection on |
| Linux A | No key | Refuse before opening the Windows volume |
| Linux A → B → A → B | External startup key | Two different kernel releases and two persistent files |
| Windows | Virtual TPM, startup key detached | Protection still on and all four handoffs visible |

## Who can read what

Windows enrolls two **alternative** BitLocker protectors on a new virtual disk. Its TPM handles ordinary Windows startup. A separate removable test drive holds a Windows-issued startup key. Linux supplies that key to [cryptsetup's BITLK support](https://man7.org/linux/man-pages/man8/cryptsetup.8.html). The Linux boot image contains no unlock secret. The no-key run checks that the startup code stops before attempting to open the volume.

Possession of that key and a copy of the disk suffices to read **the entire Windows volume**. It is a standalone credential, distinct from the [combined TPM and startup key protector](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/manage-bde-protectors). Anyone able to copy it can keep using it until its authorization is revoked. Never embed it in the EFI partition, an initramfs, a repository or a log.

Treat all installations as mutually trusted. The mounted Windows volume is writable by Linux root. Windows administrators can also modify the Linux images. Secure Boot verifies the signed early boot code. It does not authenticate the writable ext4 root or isolate one installation from another. The lab enrolls its own temporary signing certificate in virtual firmware **before** Windows turns BitLocker on. Stock PCs and retrofitting an encrypted PC remain untested.

## Boot choices proposed for Unsplit

Use a persistent random ID per installation. The display name, distribution and kernel version can all change independently. Multiple kernel versions for one installation should point to that installation's **same** root. Even two identical copies of Ubuntu need distinct IDs and root images.

| Example selection | Default path | Recovery path |
| --- | --- | --- |
| Windows | Windows Boot Manager | Windows recovery |
| Ubuntu · Work | Work's current signed kernel image | Work's previous signed image |
| Ubuntu · Test | Test's own current signed image | Test's GRUB menu |
| Arch | Arch's own GRUB menu | Arch's fallback signed image |

The Linux distribution supplies its kernel, matching modules and early startup environment. A small Unsplit component in that environment opens the outer volume, checks the selected image and mounts it as root. No common Unsplit kernel is required. A [Unified Kernel Image](https://uapi-group.org/specifications/specs/unified_kernel_image/) can package the kernel, early startup files and installation ID in one signed EFI file. Store it outside encrypted `C:` where firmware can read it.

Offer direct launch by default and an optional GRUB path per installation. GRUB must have a configuration accessible before unlocking Windows and a trusted path to its installation's signed boot files. A stock GRUB configuration inside the nested ext4 image alone cannot bootstrap that process. Keep a working previous kernel and matching modules until the next boot succeeds. Give each distribution an update hook and its own EFI paths so that an update or removal touches only that installation.

The lab uses two fixed IDs, `xa` and `xb`, and selects the EFI image via virtual boot order. The [separate desktop lab](../desktop/README.md) exercises a signed boot menu with Ubuntu. Boot menu integration on this encrypted disk, GRUB, distribution update hooks and Arch remain open.

## Reproduce the experiment

Use a private Linux x86-64 test environment with KVM, four virtual CPUs, 6 GiB guest RAM and room for a disposable 80 GiB sparse disk plus installation media and build files. Keep the temporary directory on private storage. It contains credentials while the lab runs. A normal exit removes the directory. An abrupt host interruption may leave it behind.

The tested tools came from Ubuntu 24.04. They include Python 3.12, QEMU 8.2.2, OVMF with Microsoft keys, SeaBIOS VGA firmware, swtpm, python3-virt-firmware, OpenSSL, systemd-ukify, systemd-boot-efi, sbsigntool, binutils, 7zip, wimtools, mtools, dosfstools, cpio, busybox-static, e2fsprogs, ntfs-3g, cryptsetup-bin and zstd. The module list in [uki.sh](uki.sh) targets the tested Ubuntu kernel builds and an Intel CPU with AES-NI. Other kernel configurations may need different modules.

Supply trusted copies of the following inputs. Use only evaluation media you are authorized to run.

* Windows 11 Enterprise LTSC 2024 Evaluation, English x64, build 26100.1742, ISO ending in `CLIENT_LTSC_EVAL_x64FRE_en-us.iso`.
* Alpine Linux 3.22.8 x86-64 minirootfs tarball.
* The two readable Ubuntu kernels in [results.txt](results.txt) and their corresponding module trees, including extra modules where packaged separately. Each directory must contain `kernel/` with the matching compressed modules. These builds are historical test fixtures.

The runner checks the ISO and Alpine SHA-256 digests in [lab.py](lab.py). Verify the kernels and modules through the distribution before supplying them. The disposable signing certificate will trust the supplied code inside this VM.

From this directory, run the parser tests with `python3 -B -m unittest -v`. To run the VM experiment as a regular user with KVM access, substitute your local input paths.

```sh
python3 lab.py /path/to/windows.iso /path/to/alpine-minirootfs-3.22.8-x86_64.tar.gz \
  /path/to/vmlinuz-6.8.0-31-generic /path/to/modules/6.8.0-31-generic \
  /path/to/vmlinuz-6.8.0-31-lowlatency /path/to/modules/6.8.0-31-lowlatency
```

The runner uses private file-backed devices, a new emulated TPM, no network and no host filesystem share. It applies Windows in Audit Mode, disables hibernation inside the guest, initializes that TPM if needed and waits for used-space encryption to finish. Windows verification boots receive a blank reporting drive in place of the key. The Linux test attaches the key drive through an emulated SATA port and mounts it read-only. On every successful Linux boot it checks ext4 before and after use, unmounts NTFS and closes the BitLocker mapping. Only the Windows guest enrolls protectors.

For the [measured boot variant](TPM.md), add `--tpm` after `lab.py` and install the additional dependencies listed there. The VM still uses virtual boot media to select each signed kernel. Only the provisioning boot has access to the startup-key drive.

This is a compatibility experiment. Hibernation, interrupted writes, real-device recovery, production key management, anti-cheat compatibility and performance require separate tests. Do not use the disposable VM's key handling as a shipping default.

## Shared space on the encrypted volume

Pass `--tpm --shared` after `lab.py` with the same inputs and the [additional TPM dependencies](TPM.md#reproduction). The combined run creates two 80 GiB logical roots on one 80 GiB virtual disk. Windows verifies the sparse attribute and runs a read-only CHKDSK on return. See the [two complete runs](shared-results.txt).

At each Linux boot [capacity](capacity) releases its previous ext4 reservation, requests discard, reads current NTFS free space and reserves unwritten ext4 extents. The target margin is 256 MiB. The guest allows an 8 MiB measurement tolerance. It writes 32 MiB, deletes it and trims. Both the NTFS free count and allocated sectors of the active image have to move by at least 30 MiB in each direction.

This is a single-writer measurement under light load. A privileged process can remove the reserve. Metadata growth, fragmented allocation and unrelated writers can exhaust the outer volume. [Handoff.lean](Handoff.lean) proves conditional bounds given a limit on that overhead. The runner cannot enforce that limit in a general desktop session. Keep this test on disposable data.
