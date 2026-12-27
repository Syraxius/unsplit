# Encrypted desktop and migration lab

**Disposable virtual computers only.** The [runner](runner.py) combines the [Windows and TPM fixture](../bitlocker/TPM.md) and [desktop experiment](../desktop/README.md). The [run record](results.txt) states which parts have actually been exercised. No host disk, host firmware variable or physical TPM is a test target.

## What boots

Windows 11 Enterprise LTSC Evaluation runs in Audit Mode from a conventional virtual GPT disk. Windows Boot Manager stays on that disk. The lab adds a test authority to a private OVMF variable store. A second virtual drive contains a signed systemd-boot menu and four unified kernel images. The runner programs the default for each Linux test. Normal Windows verification boots omit that drive. There is no dependency on starting Windows before every Linux boot.

The Ubuntu and Mint entries use two specific Ubuntu kernel builds with matching modules. The alternate Mint entry uses the other build against the same root. Each menu entry includes the kernel, an early environment and a slot identity. The fourth image has a valid firmware signature and a different TPM policy signer. It must stop before opening BitLocker. These selections model authorized fallback and refusal. They do not implement unattended package updates, revocation, GRUB integration or a permanent ESP installer.

Before installing Windows, the builder checks the revocation update in each desktop image against a pinned hash. It appends the entries to the private OVMF template, checks that existing data survived and seals only after this preparation. A future firmware or revocation change can still prevent release. The earlier [failed trial](results.txt) illustrates the need for a separately tested recovery and re-enrollment procedure.

After initial Windows provisioning, the VM seals a Windows-issued startup credential for early Linux use, checks the release phase and detaches the external key drive. An authorized Linux administrator can access the entire unlocked Windows volume and both Linux roots. The mutable desktop filesystems are outside the measured boot mechanism. See the [security limits](../bitlocker/TPM.md#security-limits).

The Windows-first run completed six checked desktop boots across two manager transactions. A third transaction repeated the five-boot sequence and returned to Windows with all eleven checks intact. Windows opened each sparse image by name, reported the expected sizes and attributes and passed read-only CHKDSK. Ubuntu reported 64,447,884 KiB available before adding Mint and 55,194,228 KiB on its first return, about 8.8 GiB less. Both filesystems retained their logical sizes. Earlier runs failed at shutdown, measured unlock or Windows file access. See the [run record](results.txt).

## Reproduction

Use an ordinary Linux account with KVM access, four virtual cores, 6 GiB guest memory and a private, local, sparse-file-capable filesystem with ample space. Budget at least 60 GiB free for a temporary run in addition to the media. The persistent manager retains generations and needs considerably more. Use isolated, disposable storage and check free space as the run progresses.

Use the [Windows baseline tools and media](../bitlocker/README.md#reproduce-the-experiment), [TPM dependencies](../bitlocker/TPM.md#reproduction), [Ubuntu media and kernel paths](../desktop/README.md#reproduce), rsync, squashfs-tools and Linux Mint 22.3 Cinnamon 64-bit. Verify the signed publisher checksum lists separately. [runner.py](runner.py) and [lab.py](../bitlocker/lab.py) pin the media hashes. The shared builder checks the Alpine archive even though the desktop image omits it. No media or signing keys ship with Unsplit.

From the project root, run the temporary lab with the four inputs in this order.

```sh
python3 -Bu -m research.bridge.runner "$windows_iso" "$alpine_tar" "$mint_iso" "$ubuntu_iso"
```

1. Prepare a virtual Windows installation and a separate 24 GiB ext4 Mint source from the Cinnamon live filesystem. Add a test account, random file, permissions, hard link, symbolic link and sparse file. This source models an offline install. It does not represent every Mint system.
2. Attach the Mint source read-only. Check ext4 before mounting without journal replay. Copy with file metadata, ACLs, xattrs, numeric IDs, hard links and sparse handling. Require an empty checksum comparison before adapting the copy for lab startup. Publish the image only after ext4 checks. Deploy Ubuntu from its two ISO layers to another image.
3. Use unprivileged graphical autologin and a session observer. Require the desktop D-Bus name, desktop and Calculator processes, correct kernel, mounted root, a private 1 MiB checksum and the [qualification sample](../../qualification/README.md). Test Mint → Ubuntu → alternate Mint kernel → Ubuntu → original Mint kernel. The observer writes ordered receipts to NTFS. The guest disables live-media verification and Linux desktop TPM provisioning in this Windows-owned TPM fixture. The builder pins the ISO hashes. Autologin, disabled services, fixed module trees and test kernels are strictly lab settings.
4. At shutdown, leave the old root, check ext4, detach the loop, unmount NTFS, probe mountability and close the BitLocker mapping. Windows must return without a key drive, see the exact handoffs and both sparse files and pass read-only CHKDSK.

## Space behavior

Both images have an 80 GiB logical size. The [guard](guard) trims unused blocks at boot and reconciles an existing unwritten ext4 reservation in place. It protects the reserve against accidental writes with a read-only bind mount and keeps a separate allocated 64 MiB emergency file on NTFS. A partial emergency allocation blocks startup. The target is 256 MiB headroom with 8 MiB measurement tolerance. The [small disk test](pressure.txt) uses the same guard.

The read-only mount can be undone by an administrator. Unanticipated NTFS metadata growth, delayed writes, crashes and other writers remain risks. This is a boot-time budget. It cannot provide continuously synchronized counters or a guaranteed safe global limit.

## Persistent manager

The [management guide](../../docs/MANAGER.md) covers the separate Windows and Ubuntu install, later Mint import, verification, rollback and test removal transactions. All state, including VM tokens and software TPM material, must remain private. A failed run can leave complete media and keys in the scratch directory. Never attach these artifacts to a report.

## Windows file-open regression

An intermediate VM returned Windows error 665 on direct file opens even with both files present in a directory listing and a clean read-only CHKDSK. [Microsoft's description of error 665](https://learn.microsoft.com/en-us/troubleshoot/sql/database-engine/database-file-operations/1450-and-665-errors-running-dbcc-checkdb) identifies exhaustion of NTFS file attributes under heavy fragmentation as one cause. A listing or clean CHKDSK alone cannot establish that Windows can open the images.

In this experiment installation copies each staged image once to a second, explicitly sized sparse file in 1 MiB units. It verifies all bytes before renaming and removing the staging file. This costs extra installation time, reads and temporary allocation. Desktop startup requests trim for extents of at least 8 MiB, which can leave smaller deleted regions allocated on NTFS. Normal switching does not recopy the root. Continued fragmentation after many desktop writes remains a risk. The lab must pass Windows file access checks before a VM can become current.

For the [small file experiment](fragment.py), run the command below with the same evaluation ISO and KVM setup, including sfdisk. It attaches only fresh virtual disks. The default uses 32,768 pairs. The command shown increases the count to the largest tested value.

```sh
python3 -Bu -m research.bridge.fragment "$windows_iso" --pairs 524288
```

The fixture writes alternating data and zero blocks to a 6 GiB file with 4 KiB requests. It packs the file using larger requests, compares all bytes and boots Windows PE for a sparse-file query on both versions and a read of the packed version. This is a control experiment without ext4 or BitLocker. A failure on the scattered file is reported separately. See the [record](results.txt) for observed behavior.

To compare ext4 allocations, run the second variant.

```sh
python3 -Bu -m research.bridge.fragment "$windows_iso" --ubuntu "$ubuntu_iso"
```

This uses a 32 GiB virtual NTFS disk. An 80 GiB logical ext4 image receives the Ubuntu minimal filesystem layer. A second image receives the same bytes in 1 MiB units. After the comparison the original gets unrestricted trim, the packed version gets an 8 MiB minimum trim size, and each gets an unwritten 45 GiB reservation inside ext4. Windows PE checks file access after these operations. The live desktop, full Windows environment and BitLocker remain outside this control.
