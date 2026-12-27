# Road to 1.0

Alpha 32 targets a GitHub pre-release. Production qualification remains separate. The current product target is one Windows 11 installation and several independently bootable Linux installations on a personally owned x86-64 UEFI machine. Keep the Windows storage and boot paths standard. Use signed Linux boot images and a visible recovery choice. An authorized administrator of any installed system is trusted with the entire volume.

A private [paired migration build](installer/MIGRATION.md) now connects Windows staging to the offline copy and boot path. Native Windows staging and real WinRE relocation require independent tests.

The [Windows app](installer/iso/README.md) supports ISO setup and copying a supported partition. It leaves partition resizing and recovery relocation out of the public workflow. See the [release checklist](qualification/RELEASE.md). One GU604VI has booted a migrated Mint copy from NTFS. [Trial results](diagnostic/results.txt) record both successes and open issues. Independent qualification is still pending.

## Acceptance checklist

Each row describes evidence required to close a milestone. A test result covers only its stated fixture. Earlier [M1–M5 results](docs/BACKGROUND.md#original-m1m5-experiments) cover the original VM prototypes.

| Milestone | Available in this tree | Still required |
|---|---|---|
| M5.5 · Project and reproducibility | MIT source, contributor and security policies, CI definition, explicit manifest, local archive verification | Owner publication, clean independent rebuild and observed hosted CI |
| M6 · Windows boot path | Windows Boot Manager, conventional disk layout, no Unsplit Windows driver in the new VM | Ordinary installed Windows, full setup and stock firmware qualification |
| M7 · Encrypted handoff | Secure Boot, Windows-issued startup key, simulated TPM, automatic Linux unlock and negative controls | Safe enrollment, protectors and recovery verification, rotation, revocation and physical TPM testing |
| M8 · Shared storage | Encrypted two-root allocation and discard, protected reserve, emergency allocation and synthetic exhaustion | Enforceable low-space policy, fragmentation, delayed writes, out-of-space recovery and Windows growth between sessions |
| M9 · Linux startup | Independent minimal roots, signed Ubuntu Desktop and [encrypted desktop experiment](research/bridge/results.txt) | Multiple installed distributions with independent updates, repeated encrypted desktop trials on real installations, supported kernel and fallback lifecycle |
| M10 · Boot selection | Signed systemd-boot menu in virtual media, kernel selection by default entry | Installed ESP integration, Windows default and direct fallback, user choice and timeout recovery. Optional GRUB needs its own trust analysis |
| M11 · Installer | [Read-only planner and private VM manager](docs/MANAGER.md), PowerShell collector with simulated inputs | Preflight on real layouts, explicit confirmation, verified backup and restore, safe refusal of unsupported targets, resumable Windows-first installation and uninstall |
| M12 · Migration | Verified synthetic Mint import, desktop checks and staging estimator | Copy existing Linux to a new image, verify contents and boot before deletion. Refuse insufficient staging space. Test fresh Windows and OEM recovery scenarios separately |
| M13 · Recovery | VM generations, staged Windows-only removal retest, rollback, synthetic restore and NTFS extension | Independent rescue path, WinRE, clean uninstall and recovery tests on the new path. Preserve acknowledged durable writes across abrupt resets |
| M14 · Updates | A pre-approved kernel swap and return, a reproduced refusal after a revocation change | Authenticated update, atomic activation, revocation and fallback through failed Linux, Windows, firmware and trust database updates |
| M15 · Assurance | C tests, Python tests, five Lean models and 512 comparisons against Python and shell code | Test correspondence with implementation and model more error and persistence states. Review all trust and storage assumptions independently |
| M16 · Reliability | Two synthetic checkpoint writer campaigns, each with 1,000 process exits | At least 1,000 automated production-path boot cycles and 1,000 separately counted realistic interruption trials across provisioning, writes, update, rollback and removal. Record every failure and retest fixes |
| M17 · Performance | Space measurements and [buffered I/O smoke test](qualification/README.md#file-workload-comparison) | Compare native and Unsplit runs on the same hardware and datasets. Target Windows ≥99% of baseline, Linux ≥95% sequential and ≥90% random throughput, ≤3 seconds added boot time excluding menu wait. Report distributions, latency and overhead |
| M18 · Compatibility | [Matrix](docs/COMPATIBILITY.md) with evidence scope | Validate normal Windows integrity settings, signed boot chain, GPU and sleep behavior, upgrades and permitted game tests. Publish per-version results and refusals |
| M19 · Independent hardware | [Local qualification kit](qualification/README.md) and automated review of redacted reports | Passing reports for at least three independently configured spare PCs including Intel and AMD. A separate tested GU604VI is required before recommending that model |
| M20 · Release | Windows preview with one setup executable | Independent security review, fixed findings, repeatable signed artifacts, verified recovery documentation, support and rollback policy, external replication and maintainer sign-off |

## Release decision

Every outstanding requirement above blocks 1.0 except optional GRUB and a model-specific recommendation outside the supported matrix. A VM run, scratch directory test, software TPM or local packaging check cannot qualify physical hardware. Administrative isolation between operating systems, deduplication and multiple Windows installations are outside this first scope.

Record the exact source revision, toolchain, fixtures, inputs, result summaries and reviewers. Stop on data loss, incorrect target selection, unauthorized unlock or an unrecoverable machine. Investigate failures before resuming. The [owner's physical trial](PLAN.md#first-physical-trial) is development evidence only. Independent replication remains required.
