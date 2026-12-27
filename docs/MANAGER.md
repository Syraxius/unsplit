# Managing the preview

Run the [management CLI](../unsplit) as a regular user on Linux. The two read-only collectors for [Mint migration verification](EQUIVALENCE.md) need root access. The commands that modify a VM take a private workspace, never a physical device. See the [first physical trial plan](../PLAN.md#first-physical-trial).

## Read-only planning on a spare machine

The [Windows preflight](../windows/Unsplit.ps1) shows the Windows volume and can save a new JSON report. Use a trusted local copy in PowerShell on a spare Windows installation. It also supports `-Json` without opening a form. Unknown BitLocker state, suspended protection and incomplete conversion block planning. A recovery-type partition alone cannot identify a usable Windows recovery environment.

On the corresponding Mint installation, with its EFI partition already mounted, collect the second report. Use both reports on the same test system. Keep inventory files private.

```sh
./unsplit inspect >unsplit-linux.json
./unsplit plan --linux unsplit-linux.json --windows unsplit-windows.json
```

The collector uses [Microsoft’s REAgentC information command](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/reagentc-command-line-options?view=windows-11) to look for a registered recovery location. Only the matching partition offset enters the report. An unrecognized format produces an unknown result. A different reported location blocks the relocation estimate. Even a match cannot establish that the partition is safe to move.

The Linux inventory measures the installed kernel and initramfs for the running release. The planner reports the deficit for that pair alone and estimates three boot images for current, fallback and update staging. It budgets at least 32 MiB per image plus 66 MiB total for the loader and headroom. A missing measurement blocks assessment. Recollect older Linux reports. The final required space depends on the actual artifacts. An estimated shortfall is a reason to investigate a smaller boot image or another boot medium, never an instruction to resize the ESP.

The planner compares ordered GPT types, offsets and lengths. Disk geometry alone cannot establish identity or freshness. Exit 2 means planning blockers, exit 1 means a failed check. Exit 0 means the estimate has no listed blockers. It never authorizes installation. The planner estimates space for a complete offline copy, metadata and a buffer. It reports the additional bytes needed on Windows and on the EFI partition separately. It rounds the additional GiB to free on Windows up to the next whole GiB. It takes no credit for freeing the original Linux partition.

- Preserve the existing firmware and factory keys. A confirmed decrypted Windows volume can be assessed with Secure Boot off. Automatic unlock would need independently qualified Secure Boot with Setup Mode off and a TPM 2.0. No physical unlock is qualified.
- Restrict the initial profile to a directly mounted Mint 22.3 Cinnamon ext4 root on the same GPT disk as Windows and its ESP. Separate data filesystems, storage stacks and unusual layouts need additional support. The VM's fixed 80 GiB images cannot hold a larger installation. The planner's estimate is for a future dynamically sized target.
- Keep the original root and boot choice during the trial. Only consider a separate reclaim operation after an independent full backup and restore, boot verification and explicit confirmation. If there is an intervening recovery partition, Windows must independently identify standard WinRE and verify recovery after any relocation. Preserve all OEM partitions. This preview cannot perform physical reclaim.

## Disposable Windows-first experiment

Use only the [lab prerequisites](../research/bridge/README.md#reproduction). Allocate a new path inside private disposable storage. The manager retains prior generations and failed copies, including keys. Each generation can consume another full virtual disk. A fallback clone on a filesystem without reflinks may be slow.

```sh
lab="$HOME/unsplit-vm-01"
./unsplit install --lab "$lab" "$windows_iso" "$alpine_tar" "$mint_iso" "$ubuntu_iso"
./unsplit status --lab "$lab"
./unsplit migrate --lab "$lab" "$mint_iso"
./unsplit verify --lab "$lab"
```

The install command provisions Windows and Ubuntu. Migration creates a separate synthetic Mint source, imports it into another sparse root and runs five desktop checks plus Windows verification. The source is a disposable fixture constructed from an ISO. Migration cannot accept an existing partition. Verification repeats the desktop and Windows checks. See the [run record](../research/bridge/results.txt) for the exact coverage of these commands.

The lab takes an exclusive lock, checks the selected disk, TPM, firmware and menu hashes, then works on a separate generation. Only a checked generation can replace the current pointer. Local checksums detect accidental changes. A writer with access to this directory can forge them. Keep the whole directory private and never use valuable data. **All changes in an unfinished session can be lost.**

```sh
./unsplit recover --lab "$lab"
./unsplit recover --lab "$lab" --rollback
```

Recovery checks the current generation and sets aside an unfinished pointer. Rollback additionally selects its verified predecessor. A failed first install has no verified predecessor. Quarantine the private workspace and repeat in a fresh directory. A corrupt active generation stops normal recovery.

The [removal retest](../research/bridge/results.txt) used a corrected lab helper in a separate working copy. The separate removal experiment requires the dual generation identifier printed by status. It retains the previous virtual computer and uses a copy for removal. It attempts to remove the startup protector, sealed credential, emergency allocation and both Linux images and requires two Windows checks. The virtual test authority, Audit Mode, test observer and fixture markers remain. This does not restore a normal consumer Windows installation or securely erase keys.

```sh
./unsplit uninstall --lab "$lab" --confirm "$generation"
```

The desktop lab needs room for both the initial staged image and a second sparse copy while packing. Their transient physical cost depends on the distribution of nonzero blocks. The read-only planner estimates a future single-copy migration and cannot predict peak storage in this VM experiment.

## Independent disk-layout rehearsal

The rehearsal copies a complete synthetic 96 MiB ext4 partition into a regular NTFS file. It reads back the image, verifies the digest, checks the inner filesystem and verifies a sample file both before and after NTFS growth. For the variant with 1,050 MiB unallocated before the OEM tail, run `python3 -B -c 'from manager.reclaim import rehearsal; print(rehearsal(tail_gap_mib=1050))'` from the checkout. Allow 6 GiB of temporary space. The two gap boundaries contain test sentinels. The rehearsal constructs separate before and after images. A check of the forced read of the resized test NTFS file does not establish Windows volume health.

See the [rehearsal results](../manager/rehearsal.txt). Run `./unsplit reclaim --rehearse` as a regular user with sfdisk, e2fsprogs and ntfs-3g tools. It takes no target argument. In a temporary directory it builds a small seven-partition GPT disk, verifies a complete backup, grows the synthetic NTFS volume, recreates a sentinel recovery filesystem, checks the preserved partition bytes and restores a Linux file from the full backup. Real WinRE, BCD registration, OEM recovery and power-loss recovery require independent trials.
