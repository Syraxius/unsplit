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

## Independent spare PC

Use a separate Windows 11 x64 PC with test data and an eligible clean Linux partition. Choose a setup eligible for persistent activation. Keep the machine on AC. Start with Windows Boot Manager and confirm Windows Recovery opens and can return to Windows. Check the recovery key is available offline if applicable. Do not share it.

1. Install from Windows. Check Installed apps, the Start shortcut and the displayed version.
2. Install a supported distribution using its own ISO wizard. Confirm the only installation target is the temporary disk. Stop if you can see a physical disk there.
3. Verify a one-time native boot, login, a small test write, normal shutdown and return to Windows. Confirm the new entry is offered for activation. Activate it.
4. Start Linux three times from the menu. Verify the test file persists and the shared free space responds to a small temporary allocation. Check each clean return to Windows and the absence of unexpected repair prompts.
5. Migrate a supported disposable Linux partition. Check the original partition boundaries and sample hashes against the baseline. Boot the copy and verify its identity. Keep the original partition.
6. On a test volume with too little space for the requested preparation, confirm refusal before any boot change. Choose a larger setup size to reach this case. Never fill the Windows volume deliberately.
7. Try a wrong name in Delete OS, then cancel. Check both systems remain. Delete only a disposable copy using its full name. Remove the boot loader from Advanced settings, verify the remaining copy survives, then confirm direct Windows boot and Windows Recovery.
8. Remove the management app in Installed apps. Confirm registration and shortcut disappear and the remaining Linux data stays intact.

## Owner hardware and disposable lab

For the existing owner PC, perform only a non-destructive app upgrade. Confirm the paired Mint installation is listed once. Check the existing signed startup path, a clean shutdown and return to Windows, and Windows Recovery. Never change the firmware keys, encryption or physical partitions to obtain a pass.

For the lab, run the [isolated Debian rehearsal](../docs/RELEASE.md#disposable-boot-rehearsal) on the downloaded installer. Check the installer, UEFI login, conversion of both the disk and an offline ext4 snapshot, preservation of both originals, repeated native starts, capacity and clean shutdown. Review the recovery and refusal cases from the matching storage fault run. This report does not qualify physical hardware.

## Record a reviewed result

Generate the correct template. Use `independent`, `owner` or `lab` for ROLE.

~~~sh
python ci/gate.py dist/test COMMIT --template ROLE
~~~

Use an anonymous machine label such as `spare-a`. Replace individual pending values with `pass` only after observing those checks. A failed, skipped or uncertain check blocks release. Report failures privately if sensitive. Never include keys, account names, hostnames, hardware identifiers, raw logs or boot receipts.

After review, the tester posts only the JSON object as a plain issue comment in this repository, without Markdown fences. Supply its comment ID from the `#issuecomment-` link. The owner posts the owner and lab results. A different person must test and post the independent result from their own account. The maintainer verifies the independence, PC and evidence before choosing the three comments. Automation checks the authors, distinct labels, exact hashes, fields and results. It cannot establish who operated a PC or what really happened there.
