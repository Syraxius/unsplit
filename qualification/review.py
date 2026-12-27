"""Review redacted spare-PC evidence for gaps. Never approve a release automatically."""
import argparse
import json
from pathlib import Path
import re
import stat
import sys

CHECKS = ("windows", "mint", "ubuntu", "direct_windows_recovery", "restore",
          "encrypted", "decrypted", "unauthorized_boot_refused", "hibernation_refused",
          "low_space", "migration", "rollback", "uninstall", "winre", "oem_preserved",
          "kernel_update", "firmware_update", "revocation_update", "windows_update",
          "sleep", "graphics", "integrity")
CUTS = ("provision", "write", "update", "rollback", "remove")
TARGETS = {"windows_percent": 99, "linux_sequential_percent": 95, "linux_random_percent": 90}
SCHEMA = "unsplit.spare.v1"


def template():
    return dict(schema=SCHEMA, candidate_sha256=None, fixture=None, reviewer=None,
                hardware=None, cpu=None, model=None, boots=0, failures=0,
                interruptions={k: 0 for k in CUTS},
                results={k: "untested" for k in CHECKS},
                paired={**dict.fromkeys(TARGETS), "added_boot_ms": None})


def check(condition):
    if not condition:
        raise ValueError("invalid or incomplete evidence format")


def number(n):
    check(type(n) is int and 0 <= n < 2**31)
    return n


def review(records, digest):
    check(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest))
    ids, cpus, gaps = set(), set(), set()
    cuts = dict.fromkeys(CUTS, 0)
    boots = 0
    model = False
    for r in records:
        check(type(r) is dict and set(r) == set(template()) and r["schema"] == SCHEMA)
        for tag in ("fixture", "reviewer"):
            check(isinstance(r[tag], str) and re.fullmatch(r"[a-z][a-z0-9-]{0,23}", r[tag]))
        check(r["candidate_sha256"] == digest and r["fixture"] not in ids)
        check(r["hardware"] == "independent-spare" and r["cpu"] in ("Intel", "AMD", "other"))
        check(r["model"] in ("GU604VI", "other"))
        ids.add(r["fixture"])
        cpus.add(r["cpu"])
        model |= r["model"] == "GU604VI"
        if number(r["failures"]):
            gaps.add("reported_failure")
        if not number(r["boots"]):
            gaps.add("machine_without_boot_evidence")
        boots += r["boots"]
        for field in ("interruptions", "results", "paired"):
            check(type(r[field]) is dict and set(r[field]) == set(template()[field]))
        for k, v in r["results"].items():
            check(v in ("pass", "fail", "untested"))
            if v != "pass":
                gaps.add(k)
        for k in CUTS:
            cuts[k] += number(r["interruptions"][k])
        for k, minimum in TARGETS.items():
            value = r["paired"][k]
            if value is None or number(value) < minimum:
                gaps.add(k)
        delta = r["paired"]["added_boot_ms"]
        if delta is None or number(delta) > 3000:
            gaps.add("added_boot_ms")
    if len(ids) < 3 or not {"Intel", "AMD"} <= cpus:
        gaps.add("independent_hardware_matrix")
    if boots < 1000:
        gaps.add("boot_campaign")
    if sum(cuts.values()) < 1000 or not all(cuts.values()):
        gaps.add("interruption_campaign")
    return dict(machines=len(ids), boot_count=boots, interruption_count=sum(cuts.values()),
                gu604vi_report_present=model, gaps=sorted(gaps),
                independent_review_required=True, production_authorized=False)


def read(path):
    def unique(pairs):
        obj = dict(pairs)
        check(len(obj) == len(pairs))
        return obj
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_size <= 65536)
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="?", help="SHA-256 of the exact release candidate")
    parser.add_argument("reports", nargs="*", type=Path)
    args = parser.parse_args()
    try:
        output = template() if args.candidate is None else review(map(read, args.reports), args.candidate)
    except (ValueError, OSError, RecursionError):
        print("Refused malformed, duplicate, inaccessible or unrelated evidence.", file=sys.stderr)
        return 1
    print(json.dumps(output, indent=2, sort_keys=True))
    return 2 if output.get("gaps") else 0


if __name__ == "__main__":
    sys.exit(main())
