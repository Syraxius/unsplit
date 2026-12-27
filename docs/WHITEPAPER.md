# Unsplit design notes

**Question.** Can two operating systems reuse the same free space on alternating boots while preserving ordinary Windows storage behavior?

**Result.** In disposable VMs, the Windows filesystem can hold multiple sparse ext4 roots. Windows and Linux both observed changes to the same NTFS allocation pool. A small test also forced ext4 to return an out-of-space error before NTFS filled. The physical safety and performance bounds remain unknown.

## Boot and storage

```mermaid
flowchart TD
    F[UEFI] --> W[Windows Boot Manager]
    F --> U[Signed Linux kernel and early userspace]
    W --> D[Windows native storage stack]
    U --> T[Check boot policy and unlock]
    T --> M[Linux NTFS3]
    D --> V[One NTFS volume inside BitLocker]
    M --> V
    V --> A[Sparse image A]
    V --> B[Sparse image B]
    A --> EA[Loop device and ext4 A]
    B --> EB[Loop device and ext4 B]
```

Only one path is active. The encrypted fixture selects signed Linux images via virtual boot media. Each kernel contains its own early userspace and slot choice. Linux can start directly after enrollment. No Windows session runs in the background. A separate experiment uses a signed systemd-boot binary with two kernel choices for a single Ubuntu root. Integrating these paths onto an installed EFI partition remains open.

**Why NTFS outside?** It lets Windows manage its boot volume directly. Ext4 needs no understanding of NTFS or BitLocker. Each image adds filesystem metadata, allocation, loop-device and writeback overhead. Logical capacity is deliberately larger than physical backing. A normal file copied into both roots still takes space twice.

## Space contract

Let N be free NTFS KiB, E free ext4 KiB after releasing the previous reservation and trimming, and M the target margin. The experimental Linux allowance is `min(E, max(0, N − M))`. To reduce E, reserve unwritten ext4 extents in a special file. Recheck both layers after changing the reservation. Each Linux startup recomputes from current measurements. This avoids moving partition boundaries.

In the [encrypted experiment](../research/bitlocker/shared-results.txt), two sparse 80 GiB roots lived inside an 80 GiB virtual disk. In the first session, NTFS went from 71,257,768 KiB free to 71,224,952 after a 32 MiB write and back to 71,257,668 after deletion and trim. The harness separately checked image sector allocation. The difference after reclaim illustrates why exact free-space equality is too strong a claim.

In the [pressure fixture](../pressure-results.txt) the same reservation function ran on 768 MiB of Linux-managed NTFS. An offline 128 MiB write reduced the next session's allowance. With alternating small files removed, a large write filled ext4 while leaving 261,752 KiB outside. Both sentinel files survived. Removal and trim restored space. The experiment models an offline writer using NTFS3. Windows was absent.

A production design needs bounds on pending writes, metadata growth, fragmentation and other consumers. It must cover stale reservations, failed discards and the time between releasing and replacing the reserve. An ordinary Linux file alone cannot enforce that contract against privileged processes. The [Lean handoff model](../research/bitlocker/Handoff.lean) proves conditional arithmetic and allowed phase transitions. It assumes correct measurements and predicates. No proof currently covers the kernel, shell scripts, storage devices or TPM.

The newer [desktop guard](../research/bridge/guard) adjusts an existing reservation in place and protects it from accidental deletion. A separate allocated emergency file remains on NTFS. A [synthetic exhaustion run](../research/bridge/pressure.txt) tested file integrity and recovery after a change in outer usage. The margin remains an experimental target.

The [migration model](../manager/Migration.lean) bounds the rounding cost of the new reservation to three KiB under exact accounting. The Lean check executes the same three shell arithmetic lines for 256 inputs and compares 256 staging, deficit and GPT calculations with the Python planner. These checks do not model filesystem writeback or hardware failures.

## Trust and recovery

The encrypted lab enrolls a startup credential once. [Measured boot](../research/bitlocker/TPM.md) gates its release on a signed policy and the early startup phase. A firmware-accepted image with a different signing policy must fail. Windows retains its own TPM startup path. The owner trusts all administrators across these systems. Startup measurements alone cannot authenticate mutable userspace.

Normal shutdown must stop writers, unmount ext4, detach its loop device, synchronize and unmount NTFS, then close any encrypted mapping. Filesystem checks after orderly shutdown cannot demonstrate persistence after sudden power loss. The older [checkpoint campaign](../windows/fault-results.txt) tests publication of host-side VM snapshots using tiny files. Production recovery must work on a single physical machine without this host.

A [desktop trial](../research/bridge/results.txt) exposed a change to the UEFI revocation database between enrollment and a later boot. The sealed policy refused release. A production update design needs independent recovery material and a tested way to authorize a new measured state. Retaining a VM generation alone cannot guarantee physical recovery.

See the [compatibility matrix](COMPATIBILITY.md) for evidence scope and [roadmap](../ROADMAP.md) for the remaining acceptance tests.
