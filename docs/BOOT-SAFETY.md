# Boot safety and encryption

## Startup options

Unsplit checks your settings and leaves them in place. Keep Windows Boot Manager available in your firmware. Use a test PC and an independently verified backup. The Windows installer itself is unsigned. Secure Boot verifies the startup chain separately.

| Windows system drive | Startup path |
| --- | --- |
| Decrypted, hibernation and Fast Startup off | Test once, then activate the menu after a clean shutdown. With Secure Boot on, use a signed profile. |
| Decrypted, hibernation or Fast Startup on | Keep Windows first and request one boot at a time. With Secure Boot on, use a signed profile. |
| BitLocker or Device Encryption with Secure Boot on | [Experimental one-time boot](#experimental-device-encryption) with an eligible signed profile and TPM. |
| Encrypted with Secure Boot off or protection status unknown | Native startup is unavailable. Leave your protections enabled. |

## Signed startup

1. For a new ISO installation or migration, choose **Prepare to sign**. On the PC, keep the prepared Linux disk in place. Copy only `request`, `manifest`, `kernel` and `ramdisk` to a trusted Linux builder. An existing, compatible signed installation can start at step 3 with its original profile.
2. Have the builder independently review the installation, boot code, kernel, ramdisk, disk IDs and requested startup mode. Verify the file hashes in the manifest and the digest of the reviewed request. Use a regular account in the [build environment](../installer/iso/README.md#build-and-verify-locally) with the pinned Debian shim and its matching MokManager. Sign only a trusted installation.

   ~~~sh
   python3 -B installer/iso/sign_profile.py "$inputs" "$reviewed_request_sha256" \
       "$shim" "$manager" "$output.usboot"
   ~~~

   The builder signs the paired kernel image and menu, then discards its temporary private key. For encrypted drives see the additional parameters [below](#experimental-device-encryption). Keep the profile private. Deliver its SHA-256 over a separate trusted channel.
3. Copy the profile to C: and open **Secure Boot → Import profile**. Compare the independently supplied SHA-256 and owner certificate. **Manage startup** opens the signed controls. For an already activated signed menu choose **Check startup**. No new key approval is needed for that same trusted signer.
4. For a new signer, follow the local enrollment instructions. Check both fingerprint rows in MokManager before entering the private approval code. Restart into Windows. Each newly generated signer requires its own approval. A trusted owner key can affect other shim installations on this PC.
5. Choose **Boot once** and restart from Windows. After reaching Linux, restart normally into Windows. For an eligible menu choose **Verify and activate**. Otherwise choose **Verify shutdown**. The app compares the Windows-volume and EFI shutdown records. Older session profiles may still require a displayed code. Preserve both records if verification fails.

Use **Recovery options → Restore Windows first** for an installed signed menu, or choose Windows Boot Manager directly in firmware. The app checks the original partitions and the registered boot entry before changing the boot order. This preserves Linux and its key. Key withdrawal is separate.

New signed profiles keep EFI runtime services available for enrolled module keys, require module signatures and protect EFI variables with a read-only mount. Use drivers signed for the installed kernel. The paired ASUS profile includes five matching Canonical NVIDIA modules. Other profiles use the distribution's drivers.

The [signed app test](../tests/signed_app_lab.py) exercised one Windows-first restart and two consecutive signed menu boots with a Debian root and synthetic NTFS in disposable firmware. Each run checked paired shutdown records and offline filesystems. The new Windows desktop workflow and an encrypted system drive still need end-to-end qualification.

## Switching with hibernation enabled

Choose **Boot once** from a direct Windows boot and use **Restart** immediately. Each switch needs a fresh request. If the request expires or Windows is servicing updates, return to Windows. Never boot a writable Linux image over a suspended Windows session. Keep power connected if shutdown stops, preserve the records and use Windows Boot Manager for recovery.

## Earlier one-time restart trial

The following instructions cover the earlier standalone trial. It requires unencrypted NTFS, Secure Boot off and **Windows Boot Manager first in firmware**. Start Windows directly and use a fresh test installation. The trial refuses a different Unsplit EFI build. It leaves the permanent boot order alone and offers no permanent activation.

Choose **Boot once** and restart immediately. Each switch needs a fresh request from Windows. Finish or withdraw previous requests with their matching kit before changing builds. Use a new installation for version 2. Earlier switch records and the existing Mint image on the ASUS are incompatible with this trial.

Unsplit checks the hibernation file, request, registry and update state with the partition read-only. A refusal here returns to Windows once storage is safely closed. A later failure stops startup. If storage stays busy, keep power connected and follow the on-screen instructions. For an unused request, return to Windows and choose **Boot once** again. The app can withdraw only a matching request after checking the firmware and previous session. Never remove a session marker manually.

Build in the [native installer environment](../installer/iso/README.md#build-and-verify-locally) with libhivex-dev and libhivex-bin. The output is a private portable executable with its own checksums. Keep it out of the public release.

~~~sh
python3 -B installer/build.py OUTPUT --native-iso-kernel /boot/vmlinuz-VERSION --restart-trial
python3 -B installer/verify.py OUTPUT --restart-trial
~~~

In isolated KVM tests, the packaged startup code accepted fresh requests with inactive blank and WAKE headers. Both synthetic Linux roots started, consumed the request, closed cleanly and passed offline ext4 checks. Two replays, HIBR, an unknown header, a pending update and an expired request each triggered a reboot with the disposable disk unchanged. These tests used generated registry hives and a minimal Linux root. A Windows desktop switch and actual Windows resume with this app still need testing.

## Earlier protected boot results

These encrypted tests predate the version 2 switch record. Repeat them on the new build before using the results to qualify it.

**Windows 11 and Debian 13 completed four round trips with Secure Boot, BitLocker, Windows hibernation and Fast Startup enabled.** Two runs used the initial signed menu and two used the revised Windows return path. For each pair, the first Linux boot enrolled a separate Windows startup key. The second reached login with the key medium detached. Windows passed an online NTFS scan after each round trip.

These results cover one disposable virtual PC and a trusted Linux build. The [Windows test program](../tests/ProtectedTrial.cs) checks the lab disk model, marker and paired partition. For a spare physical PC, use the [read-only inventory](../qualification/README.md#windows-protected-boot-inventory).

### Signed menu and TPM tests

| Case | Observed result |
| --- | --- |
| Normal restart | Windows queued a temporary firmware entry. Debian reported Secure Boot and kernel lockdown. The first boot extended the sparse image. Each run verified shutdown twice and consumed the request. |
| Later credential access | Once early boot ended, a second request for the startup key failed. A separate dummy-credential test accepted an approved update and rejected an independent signing policy. |
| Hybrid shutdown | After a queued switch and `shutdown /s /hybrid`, the startup image asked to resume Windows and powered down before checking the Linux root. The test used a disposable disk overlay. |
| Hibernate and resume | After powering back on, a Windows process verified its original process ID and an in-memory value against a saved digest. The next Windows boot checked its result and passed the online disk scan. A separate Linux boot with an unfamiliar hibernation header stopped safely. |
| Windows S3 sleep | The virtual display driver prevented S3. Two headless runs confirmed suspend, wake and memory retention. The first run timed out during Windows shutdown. The following scan repaired log and cache entries and a repeat scan was clean. The second run used the virtual power button to shut down and passed its first scan. Neither run booted Linux during sleep. |
| Windows selected in the menu | Starting the Microsoft loader from GRUB triggered BitLocker recovery on this virtual PC. The revised menu restarts to the existing firmware default. Firmware started Windows Boot Manager directly, the TPM unlocked Windows and the session and disk checks passed. |
| Canceled or interrupted switch | Cancellation worked both before restart and after the test machine lost power at the menu. The latter returned to Windows and passed the disk and previous session checks. This does not test power loss during a write. |
| Windows servicing | A pending optional feature returned 3010. The Windows Update API said no restart was needed, but Component Based Servicing reported one. Unsplit refused the switch. Windows finished installation, then passed the disk and session checks. KB5045934 separately installed without leaving a pending restart. |

### Physical Windows inventory

Windows 11 Home on a GU604VI reported a ready TPM, Secure Boot off, firmware Setup Mode on and an unencrypted C: drive. Windows had saved a preference for Fast Startup, but hibernation was disabled and `powercfg /a` confirmed that Fast Startup was unavailable. Windows Recovery was registered. The existing 882 GiB Mint image had a clean ext4 superblock with a matching shutdown record. This check did not run a full ext4 scan.

Windows denied the update agent query in a remote session. The [inventory](../qualification/ProtectedReadiness.ps1) preserved the remaining checks and reported the update state as unknown. A separate check from the signed-in desktop and the servicing registry both reported no pending restart.

Two automated sleep requests produced only request events. Manual Sleep followed by a keyboard wake produced matching Kernel-Power events 506 and 507. Windows reported 19.16 seconds asleep during the 20.20 second [Modern Standby session](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/modern-standby-sleepstudy). This covers one short Windows sleep cycle with hibernation disabled.

With hibernation temporarily enabled, Windows resumed from S4 on the ASUS. The same process verified its 1 MiB in-memory sample. A subsequent command-line hybrid shutdown request followed by direct Windows startup led to a full boot (Kernel-Boot event 27, type 0) with no new resume event.

A second trial used **Start → Power → Shut down** and selected Windows from the existing Unsplit menu. Windows confirmed Fast Startup (boot type 1, target state 6, effective state 5 and a 3,017 ms hibernation read). Both the shutdown and startup paths changed, so the reason for the earlier full boot remains unknown. After restoring the initial settings, NTFS reported a clear dirty bit and empty corruption and verification queues. No Linux boot was attempted with a saved Windows session on this PC.

Selecting Windows Boot Manager from the firmware menu started Windows directly. Unsplit remained the permanent default. The protected menu requires Windows Boot Manager as the default for a reliable return to Windows, so this PC is still unqualified for protected boot.

### Earlier tests

Three earlier Windows → Debian → Windows cycles used a removable key on every Linux boot.

| What ran | What we observed |
| --- | --- |
| Windows 11 Enterprise LTSC evaluation, build 26100.1742, 116 GiB virtual disk | Secure Boot and BitLocker protection were on. Windows used its virtual TPM with the external key detached. Hibernation and Fast Startup remained enabled on all three returns. |
| First two cycles | A separate virtual EFI disk started a signed Linux image through Debian shim and systemd-boot. Both reached Debian login and closed normally. |
| Third cycle | The [Windows staging code](../installer/ProtectedSetup.cs) installed the pinned shim and signed image on the test system EFI partition, read back `BootNext` and checked that `BootOrder` stayed unchanged. Firmware selected that entry. Shim launched the image directly. |
| Linux and disk checks | Debian 13 reported Secure Boot and kernel lockdown. The sparse ext4 image grew from 16 to 73 GiB. After each restart, Windows verified the filesystem ID, size and shutdown record. All three `chkdsk /scan` runs reported no problems. |
| Refusal tests | Missing startup key, consumed request, a real saved Windows session with `HIBR` and an unrecognized hibernation header all stopped startup before Linux login. The clean rebuild also rejected a plaintext replacement disk with the expected partition ID. The read-only disk hash stayed unchanged. |

### What the switch requires

1. Windows checks the paired disk, BitLocker protection, Secure Boot, pending updates and boot files. [The firmware check](../installer/Firmware.cs) requires a direct Windows boot and Windows Boot Manager first in the existing boot order. Unsplit writes a [single-use request](../installer/RestartRequest.cs) for the Windows partition and Linux installation. The version 2 switch record also identifies the temporary firmware entry, a random switch ID and the Windows hardware clock policy. The helper publishes each record by renaming a flushed temporary file. An interrupted publication may leave a temporary file. Preserve it for review. A cancellation revokes the matching request first so that a failed firmware readback can be retried without authorizing Linux. A different one-time boot remains untouched.
2. The user restarts Windows. The [signed startup image](../installer/iso/protected-host) opens BitLocker read-only using a separate Windows-issued startup key. A [registry check](../installer/iso/restart-check.c) requires cleanly closed SYSTEM and SOFTWARE hives, a Windows shutdown timestamp within five minutes after the request, a recent boot and no recognized pending servicing flags. The [Windows update check](https://learn.microsoft.com/en-us/windows/win32/api/wuapi/nf-wuapi-isysteminformation-get_rebootrequired) also runs before queuing.
3. A blank first page or `WAKE` is only one signal. The protected path also checks NTFS, Linux storage, prior shutdown markers and the restart request. The initial time check uses the raw hardware clock and one Windows convention. Linux must agree on UTC or local time and the active local offset, even in a zero-offset zone. The startup code saves the validated request and shutdown time in memory. It checks the same evidence again after the read-only Linux filesystem scan and again after opening the writable mount. A slow scan cannot renew an expired request. Activation consumes the request. A suspended or ambiguous session must return to Windows. Never delete the hibernation file to continue.

### Verifying a version 2 shutdown

Capture the guest serial output for the Linux shutdown. Require a normal shutdown or restart, no STOP message and a final `UNSPLIT-CLOSED` line. The line appears only after the NTFS unmount and probe and, when applicable, removal of the encrypted mapping. In Windows run the matching helper's `check-ext4` command and compare its **Switch SHA-256** with the complete digest on that line. Also require a clean `chkdsk C: /scan` and independently confirm the expected Windows protection state. Missing or mismatched evidence leaves the run unverified.

The file named `closed` records only the ext4 check for this switch. A subsequent NTFS or encryption failure can leave that file in place. `check-ext4` returns 0 for the image check alone. The old `check` command returns 2 even when this check passes, because Windows cannot confirm the final Linux shutdown steps by reading the file.

The first lab switch uses `queue`. For the next switch, provide the previous run's complete, independent serial capture with `queue C:\Lab\last-run.log`. The helper checks lockdown and the matching final closure in order. An incomplete receipt, duplicate run, failure message or mismatched digest blocks the next switch. Treat the capture as trusted operator evidence. A transcript cannot authenticate itself.

The tests used Microsoft trust in OVMF and a temporary owner certificate in a private copy of its variables. Windows used a software TPM. Linux enrollment used a separate virtual USB drive with a [standalone startup key](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/manage-bde-protectors). **That key grants access to the entire Windows volume.** An authorized Linux administrator can access Windows data. The startup key is never embedded in the boot image. Only a TPM-sealed credential is stored on the system EFI partition.

Two early snapshot runs exposed a device name that disappeared during shutdown and a wait for udev after it had stopped. The fixes preserve the verified device path and check that the mapping disappears without waiting for udev. The converter now includes the matching signed `dm-zero` module used in the encrypted cycles.

## Release requirements

| Feature | What we verified | What remains |
| --- | --- | --- |
| Secure Boot | Windows 11 queued enrollment and removal through its firmware APIs. Debian shim accepted the same signed menu only while trusted in OVMF. | Qualify the signed Mint path, recovery, updates and revocation on stock hardware. |
| NVIDIA | The paired Mint build loaded the signed driver on the ASUS RTX 4070. | Verify the new installer on physical hardware, including graphics and compute across kernel updates. |
| Windows power settings | Full restart worked. A hybrid shutdown and pending servicing blocked Linux. | Verify workload preservation, sleep and crash recovery on encrypted physical systems. Linux hibernation remains disabled. |
| BitLocker | Windows kept its own TPM protector. Linux used a separate TPM-sealed key after enrollment. | Test recovery, enrollment, updates, key rotation and removal on an already encrypted physical PC, including Windows Home Device Encryption. |

### Local owner approval

The [owner kit](../installer/iso/owner_lab.py) pairs one reviewed conversion with the Windows and EFI partition IDs of a disposable guest. The builder signs the Unified Kernel Image (UKI) and then embeds its digest in the graphical GRUB menu before signing the menu. It discards the private key before starting any guest. A future build gets a different key and needs another approval. A production signing and update policy is still required.

The [Windows helper](../tests/OwnerTrial.cs) publishes a separate copy of Microsoft-signed Debian shim and its matching MokManager. The [request code](../installer/OwnerRequest.cs) can queue enrollment or deletion of the embedded public certificate. Only [MokManager](https://github.com/rhboot/shim/blob/16.1/MokManager.c) changes the Machine Owner Key (MOK) list after local confirmation. Shim's owner trust can affect other installations using shim on that computer. The certificate holder can authorize boot code. Keep all approval codes private.

In a fresh OVMF guest, an unrelated certificate was enrolled first. Declining Unsplit's request left trust unchanged. Shim rejected the menu until approval, then started the signed menu and Linux with kernel lockdown. A missing Windows restart request caused the read-only startup guard to return toward Windows. After targeted deletion, shim again rejected the same menu. The unrelated owner certificate and firmware PK, KEK, db and dbx matched their original values. A separate synthetic NTFS test with the approved chain reached a minimal Linux root, closed cleanly, passed offline ext4 checks and refused a replay without disk changes.

Both enrollment and removal tests also interrupt MokManager after it consumes the request list. The harness verifies the remaining authorization and the unrelated owner's certificate. The portable harness imports just the pending request variables from the C# test adapter into private OVMF storage. The separate Windows run below used the operating system's firmware APIs.

To repeat the [storage test](../tests/owner_storage.py) on a disposable Debian builder, use the dependencies below, a matching kernel and modules, static BusyBox and `hivexsh`. Set `TMPDIR` to a short path on a filesystem with sparse file support. The test creates its own registry hives, tiny Linux installation, keys, firmware and disks. It removes these files when it finishes.

~~~sh
python3 -B tests/owner_storage.py /boot/vmlinuz-VERSION "$shim" "$manager"
python3 -B tests/owner_storage.py /boot/vmlinuz-VERSION "$shim" "$manager" --slow-local
python3 -B tests/storage_faults.py /boot/vmlinuz-VERSION
~~~

The first run includes a local versus UTC disagreement at zero offset and an eight-hour-old shutdown. The second run sets a Singapore local hardware clock and inserts a 305-second delay in the read-only check. This simulates a slow scan. The [storage failure tests](../tests/storage_faults.py) use ordinary and dm-crypt devices, including a busy root and failures of the final probe and mapping close. The harness requires the busy guests to stay powered on until it terminates them. These tests exercise cleanup without unlocking BitLocker.

#### Windows 11 owner approval with version 2

A fresh Windows 11 Enterprise LTSC evaluation guest used Secure Boot, OVMF, a software TPM, an unencrypted system volume and hibernation off. The paired installation was a minimal Debian test root on the same virtual disk. Both systems treated the hardware clock as local time with zero offset.

* The local Windows dialog closed on focus loss and after 30 seconds. Capture exclusion read back as enabled. The test withdrew a pending request through masked input. Redirected approval failed. This exercise used automated local UI input. It did not test a remote desktop or attempt to block host recording.
* Windows requested enrollment. The guest confirmed the paired certificate fingerprint in MokManager. The signed kernel reported Secure Boot and lockdown. The startup image verified the restart evidence three times and reached the writable Linux root.
* The Linux shutdown digest matched the digest read by `check-ext4` in Windows. The broader `check` returned 2 as expected. Windows confirmed Secure Boot and `chkdsk C: /scan` found no problems. Queuing and canceling the next switch invalidated the previous receipt.
* After targeted removal in MokManager, the certificate and pending requests were absent. The platform databases and boot order matched their values before removal. Windows Boot Manager then started Windows directly with Secure Boot on and the NTFS dirty bit clear.

This run did not cover the existing Mint installation, encrypted startup or a physical PC. The guest used disposable signing keys.

#### Earlier Windows 11 owner approval round trip

One isolated Windows 11 Enterprise LTSC evaluation guest (build 26100, Q35, OVMF, software TPM, unencrypted NTFS) ran the [Windows owner kit](../tests/OwnerTrial.cs) in its local console. We used the minimal Debian test root with SATA drivers added for the guest disk. Virtual keyboard input confirmed the lab certificate in MokManager. The test did not write the owner list from the host.

1. Windows staged a 16 GiB ext4 image and queued a one-time approval boot. The fingerprint matched and enrollment succeeded. Windows Boot Manager remained first.
2. The signed menu and kernel started with Secure Boot and lockdown. The first Windows restart left an unexpected `regf` prefix in the hibernation file. Unsplit refused write access and returned to Windows. A restart alone cannot establish that a volume is safe. We kept the unknown-header refusal and added a regression case.
3. Windows canceled the unused switch. After a full hibernate and resume cycle, Windows issued a fresh request and restarted. Both shutdown checks passed. Linux reached its minimal init process, expanded the sparse image to 69 GiB and closed normally. Windows accepted the shutdown receipt, reported Secure Boot enabled and returned exit code 0 from `chkdsk C: /scan`.
4. Windows requested targeted removal. MokManager removed the certificate and preserved the platform databases and boot order. Replaying only the earlier one-time boot selection in a disposable firmware copy produced an explicit Secure Boot rejection before the Linux kernel started.

The enrollment applies to this disposable signing key. The test did not cover a desktop session, a physical keyboard, an existing Mint installation or BitLocker with this enrollment method. The earlier encrypted Windows round trips used pre-enrolled trust.

### Secure Boot and drivers

The firmware verifies the first loader. A trusted loader can verify the next stage, and a Linux kernel can enforce signatures for kernel modules. [Ubuntu describes this chain](https://documentation.ubuntu.com/security/security-features/platform-protections/secure-boot/). Some [Windows games require Secure Boot](https://help.ea.com/en/articles/technical-issues/secure-boot/). Keeping it enabled alone cannot guarantee anti-cheat compatibility.

The unsigned path [pairs the GRUB executable](../installer/Native.cs) to a PC and loads a [separate kernel and ramdisk](../installer/iso/native.cfg). Pairing changes the executable. The signed path signs the final menu after pairing. Checksums alone cannot establish trust if their reference values can also be replaced.

The [Secure Boot test](../installer/iso/secure_boot_lab.py) used Microsoft trust in a private OVMF variable store and pre-enrolled a temporary Machine Owner Key (MOK) for shim. A Unified Kernel Image (UKI) bound the kernel, early startup files and command line together. The test went directly from shim to the UKI, skipping the graphical menu. It never enrolled a key on the host.

- A signed Debian 13 boot reached login with Secure Boot and kernel lockdown active. The sparse ext4 image grew from 16 to 69 GiB on synthetic NTFS. Shutdown produced a clean receipt. All five read-only ext4 checks passed with more than 42 GiB of headroom.
- An unapproved signer, an unsigned image and a repeat with the original unenrolled firmware variables each produced an explicit signature refusal.
- The test used Debian shim 16.1 and kernel `6.12.117+deb13-amd64`. The NTFS fixture contained test directories, with no installed Windows.

On Ubuntu kernel `6.8.0-137-generic`, the matching distribution-signed `linux-modules-nvidia-595-server-open` driver cleared signature checks in all four combinations of EFI runtime services and local module key enrollment. A separately built, locally signed open module passed only with EFI runtime services available and its key enrolled. The unsigned path requests `efi=noruntime`. The tests reached the driver's hardware probe without an NVIDIA device attached. See [Ubuntu's driver guide](https://documentation.ubuntu.com/server/how-to/graphics/install-nvidia-drivers/) for kernel matching and signing.

#### Signed Mint boot on disposable firmware

The [paired Mint builder](../installer/iso/mint_secure.py) starts with a previously verified Mint 22.3 boot image, the matching 7.0.0-44-generic kernel and its six-partition layout. It produces a separate directory for the signed menu and UKI, a pinned Microsoft-signed shim with its matching MokManager, and two public certificates. It makes no firmware or installation changes. The driver certificate belongs to Mint. By default the builder discards its temporary signing key. Updates that reuse an approval require the separate offline signing workflow below.

The Ubuntu kernel needs EFI runtime services to import Mint's locally enrolled driver certificate in this configuration. The signed path mounts EFI variables read-only during startup. A privileged administrator can remount them. The kernel enforces signed modules, and an early check stops if the expected driver key identifier is missing from the kernel's certificate log. This check helps diagnose enrollment. The kernel verifies the driver when loading it. A changed Mint startup archive requires a new review.

Use only a trusted, independently pinned source UKI and module certificate in an isolated, unprivileged environment. A hash supplied alongside an unknown download cannot authorize that download. The build extracts the trusted archive. Never supply an arbitrary ISO, disk or user-controlled archive. Keep all paired files out of source control.

~~~sh
python3 -B installer/iso/mint_secure.py "$base" "$base_sha256" "$esp_guid" "$windows_guid" \
  "$shim" "$manager" "$module_der" "$module_sha256" "$kit"
python3 -B tests/mint_signed_boot.py "$fixture_files" "$kit" "$verified_catalog_sha256"
~~~

The [test harness](../tests/mint_signed_boot.py) needs the owner lab tools, KVM, iasl, a short temporary path and sparse file support. The private fixture directory contains the matching Mint startup archive as `mint.img`, the uncompressed `nvidia.ko`, and `geometry.json` with disk `id`, `bytes`, `sector` and six `parts` with `start` and `bytes` in bytes plus `id` and `parttype` GUIDs. The final argument pins the SHA-256 of the kit's SHA256SUMS file.

The guest created fresh NTFS and ext4 filesystems. Its only pre-enrolled local certificate was Mint's module key. Shim rejected the unapproved menu. After MokManager approval the signed boot reached the paired Mint initramfs, verified lockdown and ran the open NVIDIA 595.112.07 module up to the hardware probe. A minimal test process recorded a persistent write. The guest reported final closure after the NTFS probe. An independent read-only guest checked NTFS flags, the new closure receipt, the absence of the active marker, all five ext4 passes and the persisted write. After targeted withdrawal shim rejected the same menu again. PK, KEK, db, dbx and the original shim-owned module entry matched their initial bytes. In a separate test with a different owner GUID, MokManager rewrote that GUID to shim’s GUID. The certificate bytes, variable attributes and platform databases remained unchanged. Exact rollback for a differently tagged list remains unqualified.

This is a supervised guest test. It uses a synthetic root and no physical GPU. The mutable Linux filesystem remains under the owner's control. Windows must be unencrypted with hibernation and Fast Startup off. The signed menu assumes one-time startup with Windows Boot Manager first. Keep these files separate from the restart trial. Never set the test menu as a permanent boot default.

#### Signed Mint with Canonical NVIDIA modules

A supervised, read-only Mint 22.3 preview on an ASUS GU604VI reported Secure Boot enabled, a Canonical module signer and an RTX 4070 running Xorg with NVIDIA 595.112.07. Windows started directly afterward and all five offline ext4 passes completed successfully.

The first writable boot on that PC reached LightDM with the new owner certificate enrolled, kernel lockdown in integrity mode and module signature enforcement active. Both displays were active. The running root used the existing ext4 image on NTFS. Five read-only mounts supplied the signed NVIDIA modules. Windows received a matching ext4 receipt and the offline checks passed. The operator missed the first shutdown display, so that session's final NTFS close remains unverified.

A second supervised writable boot reused the enrolled certificate and confirmed that the TPM library installed during the first session persisted. Both TPM services started automatically. Mint reported zero failed system units and NVIDIA detected the RTX 4070.

On the second shutdown, the operator photographed the code displayed after NTFS closed. It matched the latest Windows request and Mint receipt. Windows Boot Manager started directly with Secure Boot enabled, no pending selection and no new shutdown report. The Windows snapshot scan found no errors. All five read-only ext4 passes completed with exit code 0.

The ext4 check warned that the last mount was in the future. Mint read the local hardware clock using UTC+7 while Windows used UTC+8. This put Mint’s initial system time one hour ahead. We aligned the time zones during that session and verified the change on disk after shutdown. A later boot must still verify the clock before network synchronization. These checks did not exercise CUDA workloads, BitLocker or other PCs.

**Mint 22.3 dependency check.** On this PC, the measured boot image enabled two TPM setup services that the previous boot skipped. Each failed five times because Mint lacked `libtss2-rc.so.0`. If this happens, run `SYSTEMD_LOG_LEVEL=debug systemd-creds has-tpm2`. When the output identifies that missing library on this release, install `libtss2-rc0t64` from the distribution repositories. Check for full TPM support again. The [setup services](https://manpages.ubuntu.com/manpages/noble/man8/systemd-tpm2-setup.service.8.html) can create a storage root key if none exists. On the ASUS we verified an existing key before starting both services, then compared its public key and the persistent handles afterward. Both services succeeded and the key and handles stayed unchanged. No additional boot key enrollment was needed.

The [paired Windows helper](../installer/MintSession.cs) uses a separate owner key for the writable build. The signed startup image checks the five distribution modules against its embedded manifest in RAM before allowing writes. It places read-only mounts over the installed modules for this session. The files in Mint stay intact. Do not enroll an old local driver key exposed to other accounts. Restricting the image now cannot recall copies of that key.

For a private rehearsal, add `--session-modules "$verified_modules_deb"` to the paired builder above. Use the pinned kernel and all five original modules in the fixture. Keep the earlier preview helper and its public certificate. Use the exact, independently reviewed historical report name for this pairing. A different shutdown failure requires its own investigation.

~~~sh
python3 -B tests/mint_signed_boot.py "$fixture_files" "$kit" "$verified_catalog_sha256" \
  --session --baseline-owner "$preview_owner_der"
python3 -B installer/iso/mint_package.py "$kit" "$verified_catalog_sha256" Session.exe \
  --session-report "$reviewed_report"
~~~

Two consecutive boots on disposable firmware saved distinct writes, produced matching shutdown receipts and passed the offline checks. The original driver files and platform databases were unchanged after targeted withdrawal.

On the paired PC, verify the helper digest independently. Keep Windows Boot Manager first, hibernation and Fast Startup off, and Windows decrypted. Back up important data separately. Use the local elevated console for changes.

* `status` checks the pairing without changing the image. `install` restricts the existing image to Administrators and SYSTEM, stages files and requests owner approval. Compare SHA-256 before approval and both fingerprint rows in MokManager. Keep the enrollment code private. Return to Windows.
* `boot` requests one writable boot. Restart promptly. Capture the 16 characters shown after normal shutdown. `verify` matches them to the latest Windows request and Mint receipt. These characters check the operator's observation and cannot authorize kernel retirement. `cancel-boot` withdraws an unused request and restores the previous records.
* If you missed the display, return directly to Windows. Keep every record and stop on an active marker, pending request, new error report or mismatched receipt. Check NTFS and run all five read-only ext4 passes on the unmounted image from a trusted environment. The matching receipt records the ext4 check. The final NTFS close remains unverified.
* After independent review, `restore-preview` can retire this build and restore the original preview records only for a matching completed session. It retains the last ticket and receipt. It cannot undo changes to Mint files. The signed preview checks the image again before mounting it read-only.
* `remove` requests targeted key withdrawal, including after a failed shutdown with no switch pending. Verify the same key in **Delete MOK**. Keep the helper and evidence. Use `cleanup` only after independent confirmation of withdrawal and a return to the original preview records. Cleanup leaves Mint, its restricted permissions and its records intact. Never reset the MOK list.

#### One supervised retry after a missed shutdown display

Only the private ASUS session kit supports this path. After the offline checks above, review the exact Windows ticket, its predecessor and the complete `closed` file. A builder can bind a new Windows helper to this return by adding `--reviewed-return-sha256` with the SHA-256 of the complete reviewed file to the packaging command. Keep the original helper. The signed EFI files and enrolled certificate stay the same.

* `check-return` runs a fresh Windows volume scan and checks the paired image and records again. It leaves boot selection alone. A clean scan cannot establish what appeared during shutdown.
* Run `checked-boot` locally as administrator for one supervised retry. It repeats the scan, checks Windows Update and the installed boot files, then preserves the unwitnessed receipt and queues one new request. The signed startup image checks ext4 offline before permitting writes. An unused request can be canceled. A subsequent session requires its own evidence.
* Only clean Windows scan results are accepted. If the scan reports repairs, needs an offline fix or fails, stay in Windows. The normal `verify` operation still requires the shutdown display. Kernel retirement still requires a separate serial capture.

#### Recurring signed Mint menu on the paired ASUS

These instructions describe the original paired helper. The Windows app can manage this menu after importing the matching private profile. It requires the existing paired Mint image, a witnessed shutdown from the previous signed build, Secure Boot in user mode, decrypted Windows storage and hibernation and Fast Startup off. A new owner certificate needs local approval. Keep the old helper, the signed files and direct Windows Boot Manager available.

The [Windows helper](../installer/MintMenu.cs) checks the firmware selection, drive layout, Mint image, previous shutdown record, EFI filesystem and available space. If necessary, it copies one obsolete Unsplit image to a private Windows directory, checks both copies against the approved digest and frees that file's space on the EFI partition. It never resizes partitions. The helper checks Windows Update at installation, trial selection and activation.

1. From direct Windows Boot Manager, run `check` and then `install` locally as administrator. Compare the owner fingerprint with the independent build record before approving enrollment. Keep the private code offline. Restart into MokManager and verify both fingerprint rows before approving the new owner. Return directly to Windows.
2. After approval, `try` shows the signed menu for **one restart**. Leave the startup preferences unchanged during this trial. Let Mint start, sign in and restart normally into Windows. The menu will be absent on that return because Windows is still first. Proceed to verification and activation. An older firmware entry named **Unsplit** may still point to an unsigned loader. Leave it alone.
   If startup stopped during read-only checks, resolve the cause in Windows. The special `retry` operation can rearm only the original, witnessed, unchanged seed with matching EFI files, signed drivers, no switch in progress and no shutdown incident.
3. From direct Windows Boot Manager, `verify` compares the first linked shutdown receipt and the separate EFI record. Only after the supervised boot and both checks pass, `activate` places the signed menu first with Windows as fallback. The menu initially remembers the previous OS with a five-second countdown.
4. To undo activation, use the firmware picker to start Windows Boot Manager directly and run `windows`. This removes only the matched menu entry and keeps Mint and the boot files. Use `remove` for separate local withdrawal of that build's owner certificate. Verify the fingerprint again. The owner journal records requests, not enrollment success.

At startup, the signed [menu](../installer/iso/mint-menu.cfg) verifies the Mint image digest and records a pending start before handing off. The [startup check](../diagnostic/mint-auto) requires the previous receipt and an independent EFI digest, checks Windows servicing flags in the offline SOFTWARE registry and refuses an unsafe NTFS state. The firmware partition stays read-only to the running desktop. After checking ext4, unmounting NTFS and verifying closure, [shutdown](../diagnostic/mint-menu-proof) updates two preallocated files on the paired EFI partition and reads them back. A missing or inconsistent record stops automatic Mint startup. Return through Windows Boot Manager and retain the records for inspection.

These checks detect incomplete transitions. A privileged party can still roll back both copies together. Offline registry checks cover specific servicing flags and cannot query the live Windows Update agent. Keep Windows in control of Windows update restarts. The approved kernel and driver set is fixed for this build.

The [disposable rehearsal](../tests/mint_signed_boot.py) uses `--session --menu-ticket` with the previous request and `--baseline-owner` with its public certificate. It exercises local approval, two successive signed boots, a stale receipt with a write audit, and targeted key withdrawal. The synthetic root uses systemd with the paired kernel and a generated registry. The registry checks need Debian's libhivex development files and hivexsh. A lab handoff to Windows Boot Manager only checks the EFI loader when no Windows installation is present.

#### Updating and rolling back a signed Mint kernel in the lab

Keep both kernels, both matching startup archives and both module directories in the Mint installation. A boot rollback changes the kernel, leaving the shared root and user data as they are. This procedure does not automate package updates or recover deleted files.

Build each version in a fresh directory with the Mint builder above. Append `--signing-key "$key" --signing-cert "$cert" --owner-digest "$owner_sha256"` for a common offline signing identity. The key file must be private. Use a dedicated, self-signed RSA certificate of at least 3072 bits with critical non-CA and digital signature constraints. The digest covers the public certificate in DER format. This path uses Python cryptography 43 or newer, OpenSSL, modinfo and the existing signing tools. Keep the signing key off the guest and out of the kit. The rehearsal discarded it after signing both versions.

For a replacement kernel add `--kernel-set "$inputs" --kernel-digest "$manifest_sha256"`. The independently verified `KERNEL` file starts with the kernel release on its own line. The remaining lines use `sha256sum` format for `kernel`, `mint.img` and uncompressed `modules/*.ko` files in dependency order, including NVMe and NTFS3. The builder checks the module versions. The running kernel enforces signatures. Review all inputs before signing.

~~~sh
python3 -B installer/iso/mint_package.py "$current" "$current_catalog_sha256" \
  "$previous" "$previous_catalog_sha256" "$out/MintTrial.exe"
python3 -B tests/mint_signed_boot.py "$fixture_files" "$current" "$current_catalog_sha256" \
  --previous "$previous" --previous-digest "$previous_catalog_sha256" \
  --kernel-digest "$current_kernel_sha256"
~~~

Both catalog digests pin the respective `SHA256SUMS` files. The harness also needs `old/mint.img` and `old/nvidia.ko` in its fixture directory. It uses the C# request generator with an in-memory firmware adapter, exports the temporary boot variables to OVMF and transfers the request to a disposable NTFS volume. It removes the fallback loader during all three selections. The test checks the actual firmware entry, kernel release, guest write, offline filesystems, matching shutdown capture, consumed BootNext and unchanged BootOrder on every return. It restores the fallback file to test rejection after removing the owner certificate.

The [Windows qualification helper](../tests/MintTrial.cs) supports `check-kit` without touching firmware. `status` inspects the paired Windows installation. All changes require the disposable Windows fixture. Run the following operations only from that fixture with Windows Boot Manager first and Windows booted directly.

1. `stage` checks and writes separate version directories. `enroll` queues local approval through MokManager. Compare the certificate against the independently recorded fingerprint. `cancel-enroll` withdraws a pending request.
2. `try-previous` requests one boot. After the first verified close, `try-current C:\Lab\previous.log` and `try-previous C:\Lab\current.log` each require the preceding run's original serial capture. Check Windows storage independently after every run. Each request binds a fresh nonce to the signed build, filesystem ID and prior receipt. A pending request can be revoked with `cancel-current` or `cancel-previous`. Preserve all evidence after a failed boot.
3. `retire-current C:\Lab\rollback.log` requires a successful final shutdown of the retained version and the exact release name for the version being removed. `retire-previous` works in reverse. Leave both versions in place if recovery is uncertain. `remove` requests withdrawal of the common owner key, which disables both versions. `cancel-remove` withdraws that pending request.

The paired helper has passed isolated component and firmware tests. Full Windows integration, a real desktop and GPU, trusted capture on physical hardware, and recovery under factory firmware remain unqualified. This flow does not change the public installer's requirements.

### Hibernation and Fast Startup

[Microsoft documents the differences](https://learn.microsoft.com/en-us/windows/win32/power/system-power-states). Hibernation saves an entire session. Fast Startup logs users out and preserves kernel state. Restart performs a full boot. Changing the Linux image can allocate clusters and update Windows filesystem metadata. [The NTFS driver warns about writes during a suspended session](https://manpages.debian.org/trixie/ntfs-3g/ntfs-3g.8.en.html).

The [power test](../installer/iso/power_lab.py) used nine synthetic NTFS filesystems with clear volume flags. Every read-only probe succeeded. The read-write eligibility probe from ntfs-3g 2022.10.3 returned the following results. No probe changed any volume bytes.

| Simulated hibernation file | Probe exit | Eligible for further study |
| --- | --- | --- |
| Absent or all zeroes | 0 | Yes |
| `hibr`, `HIBR` or a two-byte file | 14 | No |
| `wake`, `WAKE`, arbitrary text or one nonzero byte at the end of the first page | 0 | No |

A clear flag, a blank page and a successful probe cannot prove Windows has fully closed the volume. The [native guard](../diagnostic/trial-hibernation.c) still refuses any hibernation file. Signed boots on two read-only test disks confirmed a stop before Linux storage checks for both `hibr` and all-zero files. These tests did not resume Windows.

In separate Windows tests on an unencrypted system, hibernate and resume preserved a running workload twice. One S3 sleep cycle preserved it as well. A pending update produced the same disk observations as a successful switch. That finding prompted the additional live and offline servicing checks in the protected path.

### BitLocker and Device Encryption

#### Experimental Device Encryption

**Encrypted system-drive boot on Windows 11 Home is untested.** The earlier encrypted system-drive rehearsal used Enterprise in a virtual PC. The Home tests used a separate data volume. The new app has passed profile generation, import validation and refusal tests. A successful encrypted round trip through the new installer remains unverified.

For the current app follow [signed startup](#signed-startup) on a disposable PC. The system drive must already have active XTS protection, a TPM protector, TPM 2.0 and a separate recovery method. Supply the matching option to the trusted signing tool.

* For an existing external startup key, use `--external` with the FAT volume ID of its medium. Attach that medium for initial pairing.
* Without an external key, use `--recovery-protector-id` with the single matching public recovery protector GUID. Verify the ID locally. Enter the recovery digits only at the expected signed Linux prompt. Never send them to a builder, type them in Windows commands or include them in reports.

Keep Windows first and use a full Restart for each request. Preserve recovery access independently. Pairing gives Linux administrators access to Windows data. Stop if the protector ID changes or the app reports a mismatch.

##### Earlier paired ASUS helper

The following helper commands apply only to the original ASUS GU604VI kit with its paired Mint image and disk layout.

Use a disposable test system with a verified backup. Pairing lets Linux administrators read and change the entire Windows volume. An interrupted write could damage either filesystem. A firmware, TPM, kernel or recovery-key change could prevent startup or prompt for [Windows recovery](https://learn.microsoft.com/en-us/windows/security/operating-system-security/data-protection/bitlocker/recovery-overview). Keep a verified copy of the matching recovery key accessible without this PC. Unsplit cannot verify that you can restore the backup or retrieve that copy.

1. Start in Windows with protection already active. Complete any [account setup](https://support.microsoft.com/en-us/windows/security/encryption/device-encryption-in-windows) privately in Windows. Unsplit never signs in, enables encryption, changes protectors or suspends protection. Run the [read-only inventory](../qualification/README.md#windows-protected-boot-inventory). A Home pairing requires an active TPM 2.0, one matching numerical recovery protector and the checks below. If multiple recovery keys are present, keep all of them and stop.
2. Use only a separately verified kit built for that installation with `--session-modules`, `--storage-modules` and `--recovery-protector-id`. Supply only the public protector GUID to the builder. The USB kit, generic installer and disposable guest programs cannot substitute for this kit. Keep Windows Boot Manager first. If a previous signed session is still active, follow the staging limits below. Do not modify its records.
3. Run the paired helper's `status` command first. For `install`, confirm the backup and displayed recovery key ID locally, then explicitly opt in. Cancel is the default. Verify the owner certificate independently before enrollment. Return directly to Windows. The helper leaves Windows protection settings alone.
4. Use `boot` to request one writable boot. Each request needs a fresh local opt-in. The first pairing takes the recovery digits only on the signed Linux startup screen. If the ID differs or the prompt is unexpected, press Esc. Subsequent boots use the TPM. After a clean shutdown, use `verify` with the 16-character shutdown code. Never enter recovery digits in a command, the Windows app or a support report.

If anything fails, keep power connected through shutdown and return directly to Windows Boot Manager. Preserve all receipts, keys and boot files. A previously paired kit may stop working after a protector change. Removing the menu alone cannot revoke a copied credential. Never delete your only recovery method.

#### Signed Mint session

**Windows 11 Home system drive, 26 December 2026.** The ASUS accepted the owner enrollment workflow with Secure Boot active. Windows then refused to create a recovery password protector for the decrypted system drive with [0x8031005A](https://learn.microsoft.com/en-us/windows/win32/com/com-error-codes-6). The drive remained 0% encrypted with zero protectors. This edition can offer [Device Encryption](https://support.microsoft.com/en-us/windows/security/encryption/device-encryption-in-windows), which can also cover other fixed drives. Leave the ASUS settings unchanged during qualification.

The read-only [Windows inventory](../qualification/ProtectedReadiness.ps1) reports Home, XTS encryption, TPM readiness and protector types without exporting IDs or secrets. Use a separate eligible Home test system for account-backed encryption. Complete setup privately, verify access to the matching recovery key on another device and wait for full protection before taking inventory. Keep keys and account information out of reports.

The private [Mint storage profile](../installer/iso/mint_bitlocker.py) adds measured unlock to one signed, writable Mint build. It requires pinned Ubuntu storage modules. The signed menu checks the UKI digest and uses a unique build directory so the initramfs can locate its own sealed credential. Choose one enrollment method when building the kit.

* `--startup-volume` takes the FAT ID of the USB containing a separate Windows startup key. Only this profile supports staging before encryption. The helper requires a standalone external key protector to queue a boot.
* `--recovery-protector-id` takes the public GUID of a numerical recovery protector. Windows checks that exact ID during staging and before queuing a boot. The local pairing screen shows it again. Match it to your offline record before pressing **P** and entering the 48 digits without dashes. Press **Esc** to cancel. The prompt accepts input on the active first virtual console for up to five minutes. The builder and Windows installer never receive the digits. The signed image and pairing manifest must agree on the ID and the package verifier rebuilds the input reader from source.

Both profiles require Secure Boot, active XTS protection at 100% conversion, a Windows TPM protector, a recovery password protector and a separate verified recovery copy. Hibernation and Fast Startup must remain off. The helper never changes BitLocker settings.

To stage a protected kit beside a working signed Mint session, independently check the current shutdown, its ticket chain and both filesystems. Pass `--stage-from "${previous_build}:${closed_sha256}"` to the session packager using the old 32-character build ID and the SHA-256 of the exact reviewed `closed` file. Run `check-stage` to verify the pairing in Windows. The local `install` action writes the new drivers and EFI files under separate names and requests approval for the new certificate. It leaves the existing Mint session intact. A subsequent Mint boot changes the receipt and requires a fresh review before staging again.

This pin authorizes staging only. It cannot queue the protected session or replace the existing shutdown receipt. After confirming enrollment, check the new files and prepare independent Windows recovery before retiring the previous build. The original helper's `restore-preview` operation still requires decrypted Windows and separate local confirmation. Keep Windows Boot Manager first.

On first boot the signed initramfs accepts only the configured input method. It verifies the TPM policy, closes the early key release window and checks that a late release fails. It opens Windows storage read-only and validates the Windows request, Linux storage and drivers before saving the sealed credential and reopening the volume for writes. The next boot uses the TPM. Missing or changed credentials require review in Windows. A new signed build requires fresh pairing.

**Pairing gives Linux administrators access to Windows data.** Anyone with a valid startup key or recovery password and the disk can read the entire Windows volume. Store recovery material separately. Never put plaintext credentials on the ESP, in a kit or in a log. When multiple recovery passwords exist, the Windows check verifies registration of the requested ID. The owner must check the ID on the copy they type. A successful volume unlock alone cannot identify which password they used.

Keep the previous working protector until the replacement has been independently tested. Deleting an EFI file or withdrawing a MOK cannot revoke copies of a BitLocker credential. Revocation requires retiring the associated Windows protector. Never retire the only working recovery path. If Windows rotates a password, review the new ID and pair a fresh signed build. The [system-volume rehearsal](../research/bitlocker/README.md#encrypted-windows-system-drive) uses a distinct Windows recovery password throughout.

The [signed Mint rehearsal](../research/bitlocker/README.md#signed-mint-storage-rehearsal) used the paired Ubuntu 7.0.0-44 kernel and a disposable TPM. Windows verified the returned file and reported a clean NTFS scan. This test did not start a full desktop on an encrypted physical Windows drive.

#### Other storage tests

**Windows 11 Home data-volume test, 26 December 2026.** Windows on the ASUS encrypted a disposable 512 MiB VHDX with a dedicated external protector. The signed Linux guest used a private virtual TPM and a copy of the data partition. It checked the 96 MiB ext4 image, saved a file, shut down and read that file on the next boot with the virtual key medium removed. Windows opened the returned VHDX with its original test key, read the Linux marker on NTFS, reported full protection and returned `NoErrorsFound` on an online scan. The laptop's C: stayed decrypted.

The [isolated repeat tests](../research/bitlocker/README.md#windows-data-volume-round-trip) passed with EFI runtime disabled and with runtime enabled and EFI variables mounted read-only. Both a missing enrollment key and a replacement virtual TPM stopped access with matching whole-disk hashes before and after refusal. The original virtual TPM still worked. These runs tested the unlock scripts, storage and signed menu. The laptop's physical TPM, Windows system-volume protectors, recovery and a full Mint boot from encrypted storage remain untested together.

**[Pairing without a startup USB](../research/bitlocker/README.md#pairing-without-a-startup-usb), 26 December 2026.** Windows 11 Home encrypted a fresh 512 MiB virtual data disk with one disposable numerical protector. A signed Mint storage test under OVMF accepted the test password on a masked console, enrolled a virtual TPM and wrote to the ext4 image. The next authorized boot read that write with the original virtual TPM alone and completed a second write. Both shutdown receipts matched. Windows opened the returned disk with its original test password, verified both NTFS markers, reported 100% XTS-AES 128 protection and returned `NoErrorsFound` on the NTFS scan.

All six refusals left the full virtual disk byte-for-byte unchanged. These covered cancellation, a wrong password, a modified request, a missing or incomplete sealed credential and a replacement virtual TPM. The harness found no literal test password in the serial logs or successful disk images. The Windows requests were simulated. The lab used a data volume and guest trust keys. The ASUS system drive remained decrypted with zero protectors. The protected Mint kit now also supports pairing with a numerical protector. Revoking that protector also revokes the associated Windows recovery password. Keep a separate verified Windows recovery method.

**[Windows 11 Home and Mint desktop](../research/bitlocker/README.md#windows-home-and-mint-desktop), 26 December 2026.** In isolated guests with Secure Boot active, Home 24H2 protected a data VHDX with XTS-AES 128. Mint 22.3 Cinnamon booted four times from its ext4 image. It opened Calculator and read the same user file across both pairings. Windows verified each replacement on a fresh boot before retiring the prior numerical protector. Each superseded pairing failed during read-only unlock with matching before and after SHA-256 digests of the full 22 GiB disk. After removal of the matched test EFI files, Windows unlocked the volume with the remaining password, found the 15 GiB image and matching receipt, and passed the NTFS scan.

The guest system drive remained decrypted. Windows Home returned `0x8031005A` for the manual system-drive TPM protector request. A separate stock Home 24H2 setup reached the network requirement after region and keyboard selection. After a normal shutdown the Windows partition still identified as NTFS. The offline lab cannot establish [automatic Device Encryption after account sign-in](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/oem-bitlocker). The Windows app never collects a recovery password.

**[Windows 11 Enterprise encrypted system drive](../research/bitlocker/README.md#encrypted-windows-system-drive), 26 December 2026.** Windows staged and queued two signed builds. Each reached Mint 22.3 Cinnamon and Calculator with the same user file, then repeated the boot using just the virtual TPM. Both retired protectors failed a read-only unlock with an unchanged 68 GiB disk. Windows recovered on a snapshot using a fresh virtual TPM and the surviving Windows-only recovery password.

The installer removed both retired boot entries and their matching EFI files. Windows then booted with the original virtual TPM, retained protection and passed its NTFS scan. The Windows boot manager hash matched its value immediately before removal. The protected kit also passed a separate packaging check with simulated identities. This covers a signed build replacement on the same kernel. Automatic Device Encryption on Windows Home, physical recovery, independent security review and OS upgrades remain open.

The [earlier BitLocker runs](../research/bitlocker/TPM.md) used Windows 11 Enterprise evaluation media and custom virtual firmware trust. Each of [two complete runs](../research/bitlocker/shared-results.txt) verified five Linux handoffs and a return to protected Windows. Windows used its own TPM protector. Linux enrolled a separate Windows-issued startup key once, then used a TPM-protected credential. Authorizing Linux gives its administrator access to the whole unlocked Windows volume.

The [new shim test](../installer/iso/measured_lab.py) used a random 32-byte value, a software TPM and a disposable 8 MiB disk. The policy fixed PCRs 7, 12 and 13 and used signed PCR 11 measurements. A second approved startup image recovered the same value. An independently authorized boot with the wrong unlock policy was rejected. After the early boot phase, both approved images were denied a second release.

The original phase tool needed EFI runtime services to see the stub measurement record. The new [phase helper](../installer/iso/pcr-phase) uses the TPM device directly to extend the [standard phase names](https://manpages.debian.org/trixie/systemd/systemd-pcrphase.service.8.en.html) in PCR 11 with [tpm2_pcrextend](https://manpages.debian.org/trixie/tpm2-tools/tpm2_pcrextend.1.en.html). Both the dummy test and the [encrypted startup path](../installer/iso/protected-tpm) worked with `efi=noruntime`. A TPM or policy change can still prevent release. There is no automatic fallback to a different protector.

A release must preserve the existing Windows protector, verify recovery access, handle policy and firmware updates, and remove only the additional protector on uninstall. [Windows Home Device Encryption](https://support.microsoft.com/en-us/windows/security/encryption/device-encryption-in-windows) needs explicit qualification. No automatic suspension, decryption or recovery-key collection belongs in the install flow.

## Reproducing the isolated tests

Use a non-root account on a disposable Debian 13 x86-64 builder with KVM, QEMU, OVMF with Microsoft keys, signed shim, systemd 257 with ukify and systemd-measure, sbsigntool, virt-firmware, swtpm, tpm2-tools, TPM2 TSS libraries, ntfs-3g, mtools, dosfstools, util-linux and the [native lab](../installer/iso/native_lab.py) dependencies. Use a trusted disposable Debian conversion and the independent manifest digest returned by `convert_native`. Keep all images and logs private. No physical storage device, host TPM or host firmware variable store is required.

```sh
export PATH="$PATH:/usr/lib/systemd:/usr/sbin"
python3 -B installer/iso/power_lab.py
python3 -B installer/iso/secure_boot_lab.py "$conversion" "$digest" "$shim" "$new_work_directory"
python3 -B installer/iso/measured_lab.py "$conversion" "$digest" "$shim"
```

The first boot test retains its disposable disk for inspection. The measured test removes the virtual TPM and disks on exit. Run [the Windows BitLocker lab](../research/bitlocker/README.md) separately with its own licensed evaluation media.

### Building the protected qualification kit

Use a trusted Debian 13 lab conversion made with `build_guest.py --native --protected`. The builder also needs Mono, cryptsetup with BITLK support, libhivex development files, glibc conversion modules and Debian shim 16.1 with the [pinned digest](../installer/iso/protected_lab.py). Build the [graphical menu modules](../installer/iso/README.md) and set `UNSPLIT_GRUB_DISPLAY` to their directory. Never sign an arbitrary downloaded installation. Use only a powered-off disposable guest and private copies of its data.

For **local approval on an unencrypted test guest**, use the matching Debian `mmx64.efi.signed` from `shim-helpers-amd64-signed`. The harness checks the approval cycle before exporting a public certificate and a Windows qualification executable. Use a short, new output path for QEMU's control socket.

~~~sh
python3 -B installer/iso/owner_lab.py "$conversion" "$digest" "$shim" "$manager" \
    "$windows_partition_guid" "$esp_guid" "$new_output"
~~~

1. Use the disposable Windows lab model and marker below with Secure Boot on, the Windows system volume decrypted and Windows Boot Manager first. Place the verified `system.raw` next to `OwnerTrial.exe`. Run `OwnerTrial.exe stage` once.
2. Run `OwnerTrial.exe enroll` at the elevated local guest desktop. Compare SHA-256 with the independent builder output and note both fingerprint rows. Save the approval code privately. The dialog closes on focus loss or after 30 seconds. Approval works only with an interactive console. Stop recording the desktop first. [Windows capture exclusion](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowdisplayaffinity) cannot prevent a camera or the host from recording a guest display.
3. Restart, choose **Enroll MOK**, then **View key 0**. Compare both rows before confirming. Shim 16.1 displays a SHA-1 thumbprint for identification. If you decline, the approval folder has no next loader, so a missing-loader message is possible. Choose Windows Boot Manager.
4. After returning directly to Windows, use `OwnerTrial.exe queue` and restart. Verify Linux and shut down normally. Return to Windows, run `OwnerTrial.exe check-ext4` and follow [all shutdown checks](#verifying-a-version-2-shutdown). Use `cancel` only for an unused Linux restart request.
5. To remove this certificate, run `OwnerTrial.exe remove`, save the new code and restart. Choose **Delete MOK** and verify the same certificate. Removing trust leaves the files in place. Discard the guest and kit after verification.

**Never choose Reset MOK.** [An interrupted request](https://github.com/rhboot/shim/blob/16.1/MokManager.c#L2393-L2497) can leave just the authorization. Return directly to Windows Boot Manager. Use the paired kit and saved code with `cancel-enroll` or `cancel-remove` to withdraw a matching pending request. Cancellation input is masked. If the journal, code or firmware state cannot be verified, stop and preserve the evidence. A cleared request tells you nothing about which keys are enrolled. Verify the owner list independently before continuing.

For **the separate encrypted guest with pre-enrolled trust**, use the following procedure.

```sh
python3 -B installer/iso/protected_lab.py "$conversion" "$digest" "$shim" \
  "$test_windows_partition_guid" "$test_key_fat_id" "$new_kit_directory" \
  --esp "$test_system_esp_guid" --variables "$private_ovmf_vars_copy" --check-boot
```

The builder verifies all conversion hashes, signs in memory-backed temporary storage, checks the signature and embeds the approved files in `ProtectedTrial.exe`. It writes a separate `approved.fd` for the virtual firmware. The optional boot check uses a temporary read-only replacement disk. No key is enrolled on the builder.

1. Use the [Windows lab](../research/bitlocker/lab.py) disk model and seed marker. Provision Windows with its virtual TPM and separate startup-key protector. Keep the test TPM state and use the kit's private firmware variables. Start directly through Windows Boot Manager. Verify that full hibernation and Fast Startup are enabled in the guest.
2. Supply the verified `system.raw` beside the executable on private virtual media. From the elevated guest console, run `ProtectedTrial.exe stage` once, then `ProtectedTrial.exe queue` just before a full Windows restart. Attach the separate virtual key for the initial Linux boot. Choose Linux and confirm enrollment.
3. After an orderly Linux restart, detach the key, return to Windows and run `ProtectedTrial.exe check-ext4` and follow [all shutdown checks](#verifying-a-version-2-shutdown). Repeat the queue, restart and checks with no key medium attached. Verify Windows protection and power settings independently on both returns.
4. Queue again and select Windows at the menu. Expect one extra restart. Confirm a direct return to protected Windows without a recovery prompt. Use `ProtectedTrial.exe cancel` to withdraw the unused request. A refused boot also needs review before cancellation. Never clear a failed Linux session marker to retry.
5. Discard the guest, private firmware variables, key medium and test kit together after testing. The disposable signing policy has no production update or recovery service.
