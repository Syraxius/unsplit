# Independent qualification kit

For the Windows installer, use the [independent release kit](RELEASE.md). The checks below cover research fixtures.

Use a spare computer managed by a tester or a lab. This preview can inventory a Linux environment and check one ordinary file across reboots. It cannot install a bootloader, wipe a disk, certify hardware or turn a VM result into a production qualification.

## Windows protected boot inventory

On a spare PC that already runs Windows 11, open 64-bit Windows PowerShell as an administrator. Run the [inventory](ProtectedReadiness.ps1) from this directory if local script policy allows it.

~~~powershell
.\ProtectedReadiness.ps1
~~~

The inventory omits machine identifiers and key material. It makes no changes to boot entries, encryption, partitions or power settings. Leave the current settings in place. A `null` result means the check could not establish the state.

- `FirmwareSetupMode` should be false for a Secure Boot trial. Preserve existing keys and firmware settings.
- Check `WindowsHomeEdition` before staging a protected Mint build. Windows Home can offer [Device Encryption](https://support.microsoft.com/en-us/windows/security/encryption/device-encryption-in-windows) and still reject manual BitLocker protector setup. If the required protectors are missing, leave encryption settings alone. A different edition still needs the actual protector checks.
- `ExperimentalHomePairing` covers the [signed Mint recovery-ID kit](../docs/BOOT-SAFETY.md#experimental-device-encryption). A `Check-` result names the first missing or unconfirmed condition. Keep existing protectors in place, including when there are multiple recovery keys. `NeedsPairedKitAndRecoveryReview` means the recorded prerequisites were present. The kit must still verify the PC, firmware and matching protector. Only the owner can verify the backup and offline key.
- `FastStartupConfigured` records the saved preference. `FastStartupWithHibernation` is false if hibernation is off. Confirm the available modes separately with `powercfg.exe /a`.
- `RecentModernStandby` shows the UTC wake time, total session length and actual sleep time for a completed Windows Modern Standby session in the last 24 hours. Compare the wake time with your test. Screen-off time can be part of the total. A newer incomplete request, missing matching event data or an unavailable log gives `null`. This observation never authorizes a boot or confirms hibernation.
- `UpdateRestartRequired` combines Windows Update and servicing checks. Either can require a restart. Both must return false before a switch. If a remote session reports an unknown status, run the inventory locally at the Windows desktop.

For the separate power tests, look for Secure Boot, a ready TPM, healthy GPT and NTFS storage, full BitLocker protection with a TPM protector, and no pending update restart. Leave hibernation and Fast Startup enabled for those tests. The paired Mint kit requires hibernation and Fast Startup off. An external key protector is optional at inventory time. A recovery protector flag cannot confirm that a tester can retrieve the recovery key. Independently verify recovery access and a restorable backup before changing a test machine. Never send anyone the recovery password or startup key.

On an unpaired PC stop after inventory. The Windows qualification executable and virtual firmware image are for the disposable guest only. Do not install them on a PC. See [the separate boot safety report](../docs/BOOT-SAFETY.md).

## Observe a Windows power cycle

[`PowerCycle.ps1`](PowerCycle.ps1) reads the Windows System log. It never changes a setting, requests a restart, or authorizes writing to a disk. Use a Windows test PC that already supports the power mode under test and can resume directly into Windows. Keep the current Unsplit installation's power requirements in place.

Run `.\PowerCycle.ps1` at the Windows desktop after a test. Compare the UTC start and wake times with your run. The script checks the newest boot or resume event in the past hour. A newer boot supersedes a prior resume. It distinguishes a shutdown that entered hibernation (Fast Startup) from a request for hibernation using [Windows power states](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ne-winnt-system_power_state). A missing event, absent timing or missing evidence of hibernation file I/O yields `null`. Treat that as inconclusive.

For a full hibernation test, first save your work. Run `.\PowerCycle.ps1 -WatchHibernate` in a local PowerShell window, then use the Windows Hibernate action. Resume directly into Windows within 30 minutes. The same process must report a new hibernate event and verify a 1 MiB random sample held in memory. Closing the window, losing the process or seeing no result leaves the test unverified. The sample and its digest are never printed. Fast Startup logs off applications, so use the report after returning to Windows for that test.

## Local test

Use Python 3.12 as a regular user. Choose a new, private directory on a filesystem with at least 1 GiB plus 32 MiB free. Use a path that survives a clean reboot.

```sh
trial="$HOME/unsplit-qualification-01"
./unsplit-qualify inspect
./unsplit-qualify prepare "$trial"
./unsplit-qualify test "$trial"
./unsplit-qualify report "$trial"
```

Reboot the spare computer normally and repeat the report. If the writer was interrupted, run `./unsplit-qualify recover "$trial"`. This checks a committed sample, completes a pending rename only after checksum verification or removes an incomplete test write. Recovery applies only to this test directory. A damaged committed sample must fail.

```sh
./unsplit-qualify report "$trial" >qualification-report.json
./unsplit-qualify cleanup "$trial" --confirm
```

The report shows `kernel_session` as `same`, `changed` or `unknown`. A local digest combines the random sample checksum and the kernel boot ID. The report omits both values and the digest. Only `changed` indicates a different boot ID since the write. A copied directory, container migration or modified report can also produce this result. It never certifies a physical reboot.

Inspect reads selected Linux system interfaces and emits categories for the CPU, storage interfaces, firmware boot mode, TPM version, Secure Boot state, kernel version and a small model allowlist. Missing permissions produce unknown values. Containers can expose a mixture of host and guest information. Verify hardware separately. The report includes no free-form system strings, serial numbers, keys, hostnames or user paths. No upload occurs. Review the report before sharing. Keep the output file outside the test directory.

## Independent lab protocol

1. Record the release commit, archive digest, fixture, firmware revision, storage controller mode and OS build in the lab's private records. Assign a non-identifying fixture label. Record which verifier witnessed the run. Exclude all personal machines and production data.
2. Start with the source tests and the [two encrypted VM runs](../research/bitlocker/README.md). Capture only the allowlisted evidence described there. Include the [encrypted desktop trial](../research/bridge/README.md) and report any boot refusals. The [Ubuntu desktop exercise](../research/desktop/README.md) is separate. Confirm the recovery path and all negative controls before progressing.
3. Physical installation is blocked in this preview. Never write the lab's FAT images to USB or use any of its guest provisioning scripts on hardware. A later hardware candidate must verify a backup restoration, require explicit designation of sacrificial storage, reject ambiguous targets and demonstrate rescue media on each machine before destructive testing.
4. For that candidate, test stock firmware, Windows Boot Manager, both Linux roots and both kernel choices, with encryption on and off. Record successful boot counts separately for each OS and each failure mode. Include cold starts, clean shutdowns, hibernation refusal, low space, kernel rollback, updates and recovery from removed boot files. Preserve a separate trusted recovery copy.
5. Verify files written on each OS after alternating boots, compare free-space counters and check each filesystem offline. Repeat with power cuts on designated hardware controlled by the lab. Confirm all previously acknowledged durable files. Process exits in a container do not count as physical power-loss evidence.
6. Stop on unexplained corruption, unauthorized disclosure, recovery loops or data loss. Preserve media privately for investigation. Report failures through the [security process](../SECURITY.md). Publish only reviewed, redacted summaries. A reviewer must match evidence to the exact release candidate and update the [matrix](../docs/COMPATIBILITY.md).

The 1.0 gate requires three independently configured spare machines including Intel and AMD. A separate GU604VI qualification is necessary for that model's recommendation.

## File workload comparison

The optional [benchmark](benchmark.py) uses Python 3.12 on the system being measured. Choose an existing absolute private scratch directory on a disposable test disk. Capture the same OS, hardware, power mode, encryption, disk fill and free space before and after the change. Keep results local. Example on Linux with a private scratch directory selected by the tester.

```sh
python3 -IB qualification/benchmark.py measure native "$scratch" >native.json
# Run in the corresponding Unsplit environment after booting it.
python3 -IB qualification/benchmark.py measure unsplit "$scratch" >trial.json
python3 -IB qualification/benchmark.py compare native.json trial.json
```

Each pass writes a fresh deterministic 32 MiB payload and reads it back in the same order. The tool checks every digest and removes the temporary file on normal exit. It reports five timings per workload with a sync at the end of each write pass. Sequential requests are 1 MiB and shuffled requests are 4 KiB. The comparison reports median throughput ratios and the spread across passes. The labels are supplied by the operator. Buffered reads may be entirely cached and Python overhead affects small I/O. This smoke test cannot establish native-equivalent performance. The production gate also needs cold and sustained workloads, realistic application traces, latency distributions and paired boot times.

## Review independent evidence

Use `python3 -IB qualification/review.py` to print a blank report. A reviewer should fill it only from witnessed runs on an independently designated spare PC. Use a different non-identifying fixture label per machine, a reviewer alias, and the SHA-256 of the exact candidate. Keep the private supporting evidence separate. Never count VM boots, process exits, synthetic results or repeated reports for the same machine.

Set `hardware` to `independent-spare`, CPU to `Intel`, `AMD` or `other`, and model to `GU604VI` or `other`. Each result is `pass`, `fail` or `untested`. Count each completed production boot and interruption exactly once. Retain every failure in the report. Paired performance fields take whole percentages rounded down and milliseconds of additional startup time rounded up, with zero for speedups. Use independently witnessed measurements meeting the [roadmap](../ROADMAP.md), including the slower direction for throughput. Leave unmeasured values null.

```sh
python3 -IB qualification/review.py "$candidate_sha256" spare-*.json
```

The checker rejects extra fields, duplicates, different candidates and virtual fixtures. Exit 2 lists missing evidence. Exit 0 only means no automated gaps were found. The GU604VI needs its own passing spare report. The checker cannot authenticate reviewers, establish that labels represent different computers, detect falsification, assess raw traces, or authorize a release. Independent review, signed provenance and owner sign-off remain mandatory.
