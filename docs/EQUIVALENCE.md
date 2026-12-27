# Mint migration verification

Use `unsplit equivalence` to find changes introduced by a trial 09 migration. It reads two offline ext4 trees and compares observations from the original and migrated Mint boots. It never mounts a filesystem, changes boot selection, repairs a volume or authorizes reclaim.

## Read the automatic result

New builds of the private paired Mint loaders collect these measurements as part of migration. The public source preview contains the read-only verifier. It excludes the experimental loaders that write to Windows.

1. Kit preparation on original Mint captures the baseline. Let startup settle for at least two minutes first. Keep the same devices attached for both observations.
2. A fresh trial 08 copy checks the baseline against the original root before opening Windows for writes. After copying, it reads both ext4 trees offline and read-only. All six tree comparisons and the baseline kernel check must succeed before it saves the measurements beside the image and creates the completion marker. Allow time for two full tree reads. The measurements include hashes, counts and failed unit names. Protect the kit, USB and Windows folder accordingly.
3. On each trial 09 boot, a temporary systemd timer starts the comparison about 125 seconds after boot. It checks the current boot against the original baseline and the **pre-boot** copy. It does not scan the live root again. A runtime finding never stops the desktop from starting.

Windows-staged migrations supply the two offline measurements in `trees.json` without an original Mint boot snapshot. The verifier checks both trees and the current boot, but cannot certify a comparison against an unobserved boot. After reclamation the original root is also absent. These reports can identify problems even when a full pass is impossible.

On a slower startup the journal can receive the first buffered kernel records more than ten seconds after boot. In that case the verifier checks the kernel source timestamp for early coverage. It compares realtime and monotonic timestamps at receipt to detect later clock jumps. Changes before journald starts cannot be measured from the buffered messages.

On the migrated system, read the result from a trusted checkout after the timer has run.

```sh
sudo python3 -IB ./unsplit equivalence status --text
sudo journalctl -b -u unsplit-check.service --no-pager
```

The root-only directory `/run/unsplit-check` holds this boot's evidence, observation and report. A full status read checks the current boot ID and recomputes the verdict. Save any needed reports privately before restarting. The journal summary may survive a reboot. A successful service exit means collection finished. Read the verdict to see whether the checks passed.

An absent or pending check returns `INCOMPLETE`. A copy created before automatic measurement cannot receive a full pass. A newer loader can still report findings from that boot. A later observation cannot reconstruct the original copy before its first write. Installing a new CLI alone leaves existing boot images unchanged.

## Collect once per stage by hand

Use a trusted copy of the tool on a disposable Mint lab machine. Keep the evidence in a private directory on separate storage, outside both trees. Use an absolute path to that directory in `$evidence` in each environment. The output includes digests, counts, kernel releases and names of failed system units. Treat it as local diagnostic data.

1. Before migration, at a stable original Mint login screen, collect the baseline. Allow at least two minutes for device initialization and time synchronization. Use the same attached devices and login state for the later boot.

```sh
umask 077
sudo python3 -IB ./unsplit equivalence boot > "$evidence/before.json"
```

2. After copying and **before the first writable boot**, collect both tree reports from a separate trusted Linux system. The operator supplies two already mounted, offline, read-only ext4 roots. Keep the source and copy quiescent through collection. Both roots must be whole filesystems with distinct UUIDs, no nested mounts and no writable aliases. A clean filesystem and a mount that avoids journal replay are prerequisites for a read-only experiment. This command cannot tell how a mount was created.

```sh
umask 077
sudo python3 -IB ./unsplit equivalence tree /mnt/original > "$evidence/source.json"
sudo python3 -IB ./unsplit equivalence tree /mnt/copy > "$evidence/copy.json"

./unsplit equivalence compare --source "$evidence/source.json" \
    --copy "$evidence/copy.json" --text
```

The partial report should show six verified offline checks and an overall `INCOMPLETE` if the copy matches. Inspect any changes before proceeding. Both collectors need root to see protected data. Comparison only reads the reports. Each tree scan reads all regular file data, which can take minutes on a large installation.

3. After an independently approved trial boot, collect the second observation at the same stage of startup. Compare all four files.

```sh
umask 077
sudo python3 -IB ./unsplit equivalence boot > "$evidence/after.json"
./unsplit equivalence compare --source "$evidence/source.json" \
    --copy "$evidence/copy.json" --before "$evidence/before.json" \
    --after "$evidence/after.json" --text
```

Omit `--text` for JSON. The CLI returns 0 on a complete pass, 2 for missing observations or findings requiring review, and 1 for invalid evidence or failed collection. An error can leave an empty output file. Keep the previous set until the next collection succeeds. Never use a later writable session to reconstruct the state before the first boot. Changes to logs, caches and user files are then legitimate differences.

## What a result means

| Evidence | What the verifier checks |
| --- | --- |
| File contents | SHA-256 of framed records in deterministic traversal order, including relative paths, file types, regular file hashes, device numbers and symlink targets |
| Metadata and links | Mode, numeric owner and group, nanosecond modification time, all readable extended attributes including ACLs and capabilities, plus hard-link relationships independent of physical inode numbers |
| Installed system | Separate digests for boot files, modules, firmware, the dpkg database, installed binaries, libraries, system configuration and systemd units |
| Identity | Distinct offline filesystem UUIDs, corresponding boot volume identifiers, different boot IDs, the same running kernel release and matching installed kernel image hashes |
| Hardware | PCI addresses, IDs, classes and bound drivers, plus a multiset of USB interface classes, vendor and product IDs and drivers |
| Services | Selected service states, active core services, newly failed systemd units and Docker startup failures in the current boot journal |
| Time and storage | Synchronization state, realtime versus monotonic clock jumps over five seconds in the first two minutes, selected NTFS3, ext4, NVMe and I/O messages |
| Expected differences | Physical root versus loop-backed Mint on NTFS, the trial marker, the accepted boot arguments, the trial's runtime masks and the original root's UUID among read-only ext4 partitions |

`PASS` means all checks in this policy matched. `INCOMPLETE` means boot evidence is missing. `REVIEW REQUIRED` takes precedence over missing evidence. A warning can require review even if it predates migration. Compare both sets of observations to distinguish a baseline fault from a regression. The trial policy is deliberately narrow. Custom original kernel parameters, differing peripheral configurations and extra runtime masks may require review.

## Proof boundary

[Equivalence.lean](../manager/Equivalence.lean) proves that the decision passes exactly when every required observation satisfies its rule, with the correct number of observations. A difference in a field requiring equality cannot pass. A review finding survives later successful checks. `./check.sh --lean` compares the complete ordered policy and every single-step decision against the Python implementation. The [migration lifecycle model](../manager/Migration.lean) separately covers the preconditions for reclaim.

The `same_result` theorem covers a deterministic operation whose only inputs are the protected observations. When the complete equality check passes for those inputs, the operation returns the same result on both sides. A service that also depends on startup timing needs separate evidence about that timing.

These are conditional guarantees. The collector, Linux and the storage stack are trusted. The reports assume complete, honest measurements and digest equality as evidence of identical inputs. They are unsigned and can be forged or replayed. The boot check reads the installed kernel file and the release string. It cannot attest the in-memory kernel. Access times, inode change times, sparse allocation, filesystem-specific flags and physical layout are outside the comparison. System state may change after collection, and a service masked by the trial may still have a timer that fails later.

Identical binaries and bindings cannot establish functional camera, audio, suspend, GPU, firmware or application behavior. The journal patterns cover selected problems only. Retain focused hardware, crash recovery and backup checks before relying on the migrated system. A report always has `reclaim_authorized: false`.
