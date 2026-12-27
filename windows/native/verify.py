"""Validate the paired Windows, Linux and offline filesystem reports."""
import re

from fixture import require


def values(log, pattern):
    matches = re.findall(pattern, log, re.MULTILINE)
    require(len(matches) == 1, f"missing or duplicate evidence for {pattern}")
    return tuple(map(int, matches[0]))


def check_ntfs(report, stage):
    require("Running CHKDSK in read-only mode." in report and
            "Windows has scanned the file system and found no problems." in report and
            "Errors found" not in report and f"DONE {stage}" in report.splitlines(),
            f"{stage} missing clean NTFS check")


def check_refusal(log):
    require("REFUSE NTFS probe status=14" in log.splitlines() and
            "PASS clean handoff" not in log, "expected hibernation refusal")


def verify(windows, linux, pressure, release):
    """Compare independent OS reports. Reject missing stages and stale counters."""
    require(set(windows) == {1, 2, 3, 4} and set(linux) == {2, 3, 4}, "missing boot report")
    for stage, report in (("pressure", pressure), ("release", release)):
        require("PASS readback" in report and f"DONE {stage}" in report.splitlines(),
                f"missing {stage} confirmation")
    mib = 1024**2
    win = {}
    for n, log in windows.items():
        for token in ("10.0.26100.", "system=C:\\Windows", "explorer.exe", "SERVICE_NAME: unsplit",
                      "RUNNING", "PhysicalDrive0 bytes = 85899345920", "PASS readback",
                      "UNSPLIT-WINPE-MARKER", f"PASS WINDOWS {n}"):
            require(token in log, f"Windows {n} missing {token}")
        if n > 1:
            require(f"LINUX-{n}" in log.splitlines(), f"Windows {n} did not see Linux marker")
        rows = re.findall(r"^before ntfs_bytes=(\d+) image_bytes=(\d+)$", log, re.MULTILINE)
        require(len(rows) == 2, f"Windows {n} missing capacity sample")
        win[n] = [tuple(map(int, row)) for row in rows]
    require(abs(win[1][0][0] - win[1][1][0] - 64 * mib) <= 8 * mib, "Windows allocation")
    require(abs(win[2][1][0] - win[2][0][0] - 64 * mib) <= 8 * mib, "Windows deletion")
    require(win[2][0][1] - win[3][0][1] >= 124 * mib, "no Windows-visible image shrink")
    require("oversize error=112" in pressure.splitlines(), "missing Windows disk-full error")
    limited, image = values(pressure, r"^limited ntfs_bytes=(\d+) image_bytes=(\d+)$")
    released, _ = values(release, r"^released ntfs_bytes=(\d+) image_bytes=(\d+)$")
    require(image == win[3][0][1] and abs(limited - 160 * mib) < 8 * mib, "pressure mismatch")
    require(min(released, win[4][0][0]) >= win[3][1][0] - 128 * mib, "recovery lost capacity")

    def sample(n, name):
        return values(linux[n], rf"^L{n} {name} ntfs_KiB=(\d+) ext4_KiB=(\d+) image_sectors=(\d+)$")

    for n in (2, 3, 4):
        log = linux[n]
        for token in (f"PASS clean handoff W{n-1} to L{n}", "/dev/loop0 / ext4 rw,",
                      "/dev/dm-1 /host ntfs3 rw,", "apk-tools", "/keep: OK",
                      "Pass 5:", f"PASS Linux {n}"):
            require(token in log, f"Linux {n} missing {token}")
        _, target, gap = values(log, rf"^L{n} reservation_KiB=(\d+) target_KiB=(\d+) gap_KiB=(\d+)$")
        source = pressure if n == 4 else windows[n-1]
        reserved = re.findall(r"^reserved_KiB=(\d+) ", source, re.MULTILINE)
        require(reserved and int(reserved[-1]) == target, "wrong Windows reserve")
        outer, inner, _ = sample(n, "start")
        require(32768 <= target <= 262144 and abs(gap - target) <= 8192 and
                abs(outer - inner - target) <= 8192, "unsafe Linux admission")
        reference = limited if n == 4 else win[n-1][1][0]
        # The first handoff includes installation. Desktop shutdown changes
        # NTFS metadata. The offline PE pressure case has a tighter bound.
        tolerance = (12 if n == 4 else 64) * mib
        require(abs(inner * 1024 - reference) <= tolerance, "cross-boot budget mismatch")
        previous = f"W{n-1}" if n != 4 else "PE"
        print(f"{previous} to L{n} Windows_KiB={reference//1024} "
              f"Linux_KiB={inner} delta_KiB={inner-reference//1024}")
        end = sample(n, {2: "written", 3: "reclaimed", 4: "recovered"}[n])
        require(abs(end[2] * 512 - win[n][0][1]) < 2 * mib, "image allocation disagreement")
    written = sample(2, "written")
    require(sample(2, "start")[0] - written[0] >= 131072, "Linux did not consume NTFS")
    require(sample(3, "start")[1] - written[1] >= 32768, "Windows deletion not credited")
    require("/payload: OK" in linux[3] and
            sample(3, "reclaimed")[0] - sample(3, "start")[0] >= 130048, "Linux reclaim")
    outer, inner, _ = sample(4, "full")
    require("No space left on device" in linux[4] and inner < 1024 and outer >= 16384,
            "no safe ext4 disk-full observation")
    require(sample(4, "recovered")[0] >= sample(4, "start")[0] - 8192, "trim did not settle")
    print("PASS installed Windows and Linux, shared NTFS allocation, bounded fill and recovery")
