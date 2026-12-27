"""Evaluate offline tree evidence and paired Mint boot observations."""
import re
from pathlib import Path

from manager.plan import load, require

TREE = "unsplit.tree.v1"
BOOT = "unsplit.boot.v1"
RUNTIME = Path("/run/unsplit-check")
DIGESTS = ("contents", "metadata", "links", "kernel", "packages", "configuration")
SERVICES = ("dbus", "systemd-logind", "NetworkManager", "display-manager",
            "bluetooth", "thermald", "power-profiles-daemon", "ssh", "docker")
CORE = ("dbus", "systemd-logind", "NetworkManager", "display-manager")
# The only two sections that may differ by design. Trial 09 is a fixed policy.
POLICY = {name: "same" for name in (*DIGESTS, "running_kernel", "pci", "usb",
                                   "services", "clock", "storage", "containers")}
POLICY.update(handoff="expected", protections="expected")
STATES = ("same", "expected", "changed", "missing")
VERDICTS = ("PASS", "INCOMPLETE", "REVIEW REQUIRED")
LABELS = {
    "contents": "Paths, types and file contents",
    "metadata": "Modes, owners, modification times and extended attributes",
    "links": "Symlink targets and hard-link topology",
    "kernel": "Installed kernel, modules and firmware",
    "packages": "Package database and installed libraries",
    "configuration": "System and boot configuration",
    "running_kernel": "Running kernel release and installed image",
    "pci": "PCI inventory and driver bindings",
    "usb": "USB interfaces and driver bindings",
    "services": "Selected services and failed units",
    "clock": "Synchronized time and startup clock adjustments",
    "storage": "Storage warnings and I/O errors",
    "containers": "Docker startup failures",
    "handoff": "Original ext4 root to the paired ext4 image on NTFS",
    "protections": "Original root read-only, trial 09 boot arguments and temporary masks",
}


def advance(verdict, required, observed):
    """One transition of manager/Equivalence.lean."""
    if observed == required:
        return verdict
    if observed == "missing" and verdict != "REVIEW REQUIRED":
        return "INCOMPLETE"
    return "REVIEW REQUIRED"


def decision(findings):
    require(findings.keys() <= POLICY.keys(), "unknown check")
    verdict = "PASS"
    for name, required in POLICY.items():
        observed = findings.get(name, "missing")
        require(observed in STATES, "unknown finding")
        verdict = advance(verdict, required, observed)
    return verdict


def fields(obj, keys):
    require(isinstance(obj, dict) and obj.keys() == set(keys), "invalid evidence fields")


def digest(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid digest")


def count(value, minimum=0):
    require(type(value) is int and minimum <= value < 2**63, "invalid counter")


def tree_evidence(obj):
    fields(obj, ("schema", "volume", "entries", "bytes", "hashes", "kernels"))
    require(obj["schema"] == TREE, "wrong tree schema")
    digest(obj["volume"])
    count(obj["entries"], 1)
    count(obj["bytes"], 1)
    fields(obj["hashes"], DIGESTS)
    for value in obj["hashes"].values():
        digest(value)
    require(isinstance(obj["kernels"], dict) and obj["kernels"], "missing installed kernels")
    for key, value in obj["kernels"].items():
        require(re.fullmatch(r"[a-zA-Z0-9._+-]{1,160}", key), "invalid kernel release")
        digest(value)


def boot_evidence(obj):
    fields(obj, ("schema", "volume", "boot", "role", "release", "image", "pci", "usb",
                 "services", "failed", "synced", "clock_jump", "storage", "containers",
                 "handoff", "protections", "readonly"))
    require(obj["schema"] == BOOT and obj["role"] in ("original", "trial"),
            "invalid boot evidence")
    for key in ("volume", "boot", "image"):
        digest(obj[key])
    require(isinstance(obj["readonly"], list), "invalid partition inventory")
    for value in obj["readonly"]:
        digest(value)
    require(isinstance(obj["release"], str) and
            re.fullmatch(r"[a-zA-Z0-9._+-]{1,160}", obj["release"]), "invalid kernel release")
    for key in ("pci", "usb"):
        fields(obj[key], ("count", "digest"))
        count(obj[key]["count"], int(key == "pci"))
        digest(obj[key]["digest"])
    fields(obj["services"], SERVICES)
    for state in obj["services"].values():
        require(state in ("active", "inactive", "failed", "absent", "activating", "deactivating",
                          "reloading", "maintenance", "refreshing"), "invalid service state")
    require(isinstance(obj["failed"], list) and all(isinstance(s, str) and s
            for s in obj["failed"]), "invalid failed units")
    for key in ("handoff", "protections", "synced", "clock_jump"):
        require(type(obj[key]) is bool, "invalid boot flag")
    for key in ("storage", "containers"):
        count(obj[key])


def compare(source, copy, before=None, after=None):
    tree_evidence(source)
    tree_evidence(copy)
    require(source["volume"] != copy["volume"], "two distinct root filesystems required")
    findings, notes = {}, []

    def check(key, ok):
        findings[key] = POLICY[key] if ok else "changed"

    for key in DIGESTS:
        check(key, source["hashes"][key] == copy["hashes"][key])
    if any(source[k] != copy[k] for k in ("entries", "bytes")):
        findings["contents"] = "changed"
    if source["kernels"] != copy["kernels"]:
        findings["kernel"] = "changed"

    for boot, tree, role in ((before, source, "original"), (after, copy, "trial")):
        if boot is None:
            notes.append(f"Missing {role} boot observation")
            continue
        boot_evidence(boot)
        require(boot["role"] == role and boot["volume"] == tree["volume"],
                f"{role} boot does not belong to this root")
        if not boot["handoff"]:
            findings["handoff"] = "changed"
        if not boot["protections"]:
            findings["protections"] = "changed"
        if boot["image"] != tree["kernels"].get(boot["release"]):
            findings["running_kernel"] = "changed"
        if role == "trial" and source["volume"] not in boot["readonly"]:
            findings["protections"] = "changed"
            notes.append("Original root was not observed as a read-only partition")
        if boot["failed"]:
            notes.append(f"{role} failed units: " + ", ".join(boot["failed"][:10]))
        for key in ("storage", "containers"):
            if boot[key]:
                findings[key] = "changed"
                notes.append(f"{role} {LABELS[key]}: {boot[key]}")
        if boot["clock_jump"] or not boot["synced"]:
            findings["clock"] = "changed"
        if boot["clock_jump"]:
            notes.append(f"{role} clock changed substantially during startup")
        if not boot["synced"]:
            notes.append(f"{role} clock was not synchronized")
    if before is not None and after is not None:
        require(before["boot"] != after["boot"], "two distinct boots required")
        if before["release"] != after["release"] or before["image"] != after["image"]:
            findings["running_kernel"] = "changed"
        for key in ("pci", "usb"):
            check(key, before[key] == after[key])
        changes = [f"{name}: {before['services'][name]} -> {after['services'][name]}"
                   for name in SERVICES if before["services"][name] != after["services"][name]]
        notes.extend(changes)
        check("services", not changes and all(after["services"][name] == "active" for name in CORE)
              and not set(after["failed"]).difference(before["failed"])
              and "failed" not in after["services"].values())
        for key in ("running_kernel", "clock", "storage", "containers", "handoff", "protections"):
            findings.setdefault(key, POLICY[key])
    verdict = decision(findings)
    return {
        "schema": "unsplit.equivalence.v1", "verdict": verdict,
        "checks": {name: findings.get(name, "missing") for name in POLICY},
        "blockers": [name for name, wanted in POLICY.items() if findings.get(name) != wanted],
        "notes": notes, "source_entries": source["entries"], "source_bytes": source["bytes"],
        "reclaim_authorized": False,
    }


def incomplete(note, after=None):
    checks = dict.fromkeys(POLICY, "missing")
    if after is not None:
        boot_evidence(after)
        if after["clock_jump"] or not after["synced"]:
            checks["clock"] = "changed"
        for field in ("storage", "containers"):
            if after[field]:
                checks[field] = "changed"
    return {"schema": "unsplit.equivalence.v1", "verdict": decision(checks),
            "checks": checks, "blockers": list(POLICY), "notes": [note],
            "reclaim_authorized": False}


def status():
    if not RUNTIME.exists():
        return incomplete("This boot has no automatic Unsplit measurements.")
    path = RUNTIME / "report.json"
    if not path.exists():
        return incomplete("No completed check this boot. Inspect unsplit-check.timer and unsplit-check.service.")
    report = load(path)
    require(isinstance(report, dict) and report.get("schema") == "unsplit.equivalence.v1" and
            report.get("reclaim_authorized") is False, "unexpected automatic report")
    keys = {"schema", "verdict", "checks", "blockers", "notes", "reclaim_authorized"}
    if "source_entries" in report:
        from manager.evidence import boot_id
        fields(report, keys | {"source_entries", "source_bytes"})
        # Windows-staged migrations measure the trees without an original
        # Linux boot observation. Keep that missing evidence explicit.
        if (RUNTIME / "trees.json").is_file():
            require(not (RUNTIME / "evidence.json").exists(), "ambiguous migration evidence")
            record = load(RUNTIME / "trees.json")
            fields(record, ("source", "copy"))
        else:
            record = load(RUNTIME / "evidence.json")
            fields(record, ("source", "copy", "before"))
        after = load(RUNTIME / "after.json")
        boot_evidence(after)
        require(after["boot"] == boot_id(), "automatic report is from another boot")
        require(report == compare(**record, after=after), "automatic report differs from measurements")
        return report
    fields(report, keys)
    require(report["verdict"] != "PASS" and isinstance(report["notes"], list)
            and all(isinstance(note, str) for note in report["notes"]), "invalid partial report")
    fields(report["checks"], POLICY)
    require(set(report["checks"].values()) <= {"missing", "changed"}, "invalid partial checks")
    require(report["verdict"] == decision(report["checks"]) and
            report["blockers"] == [k for k, v in POLICY.items() if report["checks"][k] != v],
            "inconsistent automatic report")
    return report


def display(report):
    lines = ["UNSPLIT MIGRATION VERIFICATION", ""]
    if "source_entries" in report:
        lines.append(f"Source: {report['source_entries']:,} entries, {report['source_bytes']:,} logical bytes")
    for state in STATES:
        section = [LABELS[key] for key, result in report["checks"].items() if result == state]
        if section:
            title = dict(same="Verified checks", expected="Expected differences",
                         changed="Needs review", missing="Missing evidence")[state]
            lines.extend(["", title, *("  " + item for item in section)])
    if report["notes"]:
        lines.extend(["", "Observations", *("  " + ascii(n)[1:-1] for n in report["notes"])])
    lines.extend(["", report["verdict"], "This report never authorizes partition changes."])
    return "\n".join(lines)


def add_commands(commands):
    parser = commands.add_parser("equivalence", help="compare offline roots and Mint boot observations")
    actions = parser.add_subparsers(dest="stage", required=True)
    tree = actions.add_parser("tree", help="hash a complete, offline, read-only ext4 root")
    tree.add_argument("root")
    actions.add_parser("boot", help="observe the current Mint boot")
    current = actions.add_parser("status", help="read the automatic report for this boot")
    current.add_argument("--text", action="store_true", help="print a human-readable report")
    report = actions.add_parser("compare", help="evaluate local JSON evidence")
    for flag in ("source", "copy", "before", "after"):
        report.add_argument("--" + flag, required=flag in ("source", "copy"), metavar="JSON")
    report.add_argument("--text", action="store_true", help="print a human-readable report")


def run(args):
    if args.stage == "status":
        return status()
    if args.stage == "compare":
        return compare(load(args.source), load(args.copy),
                       load(args.before) if args.before else None,
                       load(args.after) if args.after else None)
    from manager.evidence import boot_snapshot, tree_snapshot
    return boot_snapshot() if args.stage == "boot" else tree_snapshot(args.root)
