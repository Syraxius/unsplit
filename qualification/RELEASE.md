# Qualify one Windows installer

Test one commit and one set of downloads. A new build, even of the same version, needs fresh evidence. Use only a spare PC with a verified, restorable backup and known working Windows recovery. Check [supported layouts](../installer/iso/README.md#requirements-and-limits), [startup options](../docs/BOOT-SAFETY.md) and [recovery](../docs/ALPHA.md#recovery) before proceeding.

## Get the candidate

Use a successful **Verify Unsplit** push to main. The maintainer provides its full 40-character commit and numeric Actions run ID. Use GitHub CLI and Python 3.11 or newer in the checked-out source. Replace COMMIT and RUN below with those values.

~~~sh
git switch --detach COMMIT
gh run download RUN -R Syraxius/unsplit -n qualification-only -D dist/test
python ci/gate.py dist/test COMMIT
gh attestation verify dist/test/Unsplit-Setup.exe --repo Syraxius/unsplit --source-digest COMMIT --source-ref refs/heads/main --signer-workflow Syraxius/unsplit/.github/workflows/check.yml --deny-self-hosted-runners
~~~

Compare the two hashes with the run summary. Stop on any discrepancy or verification error. The installer has no Windows publisher certificate. GitHub verifies its build origin. Do not disable Windows protections to run it.

## Windows 11 hardware

The owner tests one Windows 11 x64 PC with an existing signed Mint installation. Use the same installer and asset list as the disposable lab. Keep AC connected. Check recovery access and the backup first. Preserve Windows, the existing installation, the partition layout and security settings. Keep any owner approval codes private.

1. Record a baseline of the partitions, signed boot entries, existing Mint image and Windows Recovery. Upgrade the app. Confirm Installed apps shows the candidate once and Installed OSes lists the original Mint once.
2. Verify an Ubuntu LTS desktop ISO against the publisher's signed checksums. Choose it in Unsplit and use the normal distribution wizard. The wizard must see only the blank setup disk as a writable installation target. Stop if a physical disk appears.
3. Prepare the new installation through the app. Check the EFI space requirement before staging. Preserve the working signed boot path. Follow the [signed startup instructions](../docs/BOOT-SAFETY.md#signed-startup) with local approval for any new signer.
4. Test a one-time boot. Verify native login to the new OS, create a small test file and restart normally. Check the paired shutdown records and return to Windows. Boot the new installation again to confirm the file persists. Verify a second clean shutdown.
5. Confirm the original Mint installation still boots through its signed menu and closes cleanly. Check that partition boundaries, Windows security settings and the original boot path are intact. Verify direct Windows startup, Windows Recovery and return to Windows.

Do not count the hosted installer test, an older build or a successful Mint boot alone as the new installation test. Never resize partitions, remove an existing OS or turn off a protection for this check.

## Disposable lab

For the lab, run the [isolated Debian rehearsal](../docs/RELEASE.md#disposable-boot-rehearsal) on the downloaded installer. Check the installer, UEFI login, conversion of both the disk and an offline ext4 snapshot, preservation of both originals, repeated native starts, capacity and clean shutdown. Review the recovery and refusal cases from the matching storage fault run. This report does not qualify physical hardware.

## Record a reviewed result

Generate the correct template. Use `owner` or `lab` for ROLE.

~~~sh
python ci/gate.py dist/test COMMIT --template ROLE
~~~

Use an anonymous machine label such as `spare-a`. Replace individual pending values with `pass` only after observing those checks. A failed, skipped or uncertain check blocks release. Report failures privately if sensitive. Never include keys, account names, hostnames, hardware identifiers, raw logs or boot receipts.

After review, post each JSON object as a separate plain issue comment in this repository from the owner account, without Markdown fences. Use each comment ID from its `#issuecomment-` link. The workflow checks the author, distinct machine labels, exact hashes, fields and results. It cannot verify what happened on a PC. Keep the underlying evidence private and review it before starting the pre-release workflow.
