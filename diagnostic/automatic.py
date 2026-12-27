"""Entry point for the pinned 08/09 verification zipapp. All paths are local to the boot."""
import json
import os
from pathlib import Path
import sys
from uuid import UUID

from manager.equivalence import DIGESTS, RUNTIME, boot_evidence, compare, display, incomplete
from manager.evidence import boot_snapshot, scan, sha
from manager.plan import load, require

LIMIT = 65536


def save(path, obj):
    data = json.dumps(obj, sort_keys=True, allow_nan=False).encode() + b"\n"
    require(len(data) <= LIMIT, "verification record exceeds size limit")
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def check_source(original_uuid, before):
    boot_evidence(before)
    require(before["role"] == "original" and before["volume"] == sha(UUID(original_uuid).bytes),
            "baseline does not belong to original Mint")


def offline(src, dst, original_uuid, copy_uuid, before):
    check_source(original_uuid, before)
    return checked_record(dict(**measure(src, dst, original_uuid, copy_uuid), before=before))


def measure(src, dst, original_uuid, copy_uuid):
    require(src.stat().st_dev != dst.stat().st_dev, "offline roots share a filesystem")
    for path in (src, dst):
        require(os.statvfs(path).f_flag & os.ST_RDONLY, "expected read-only roots")
        require(not any(line.split()[4].startswith(str(path) + "/")
                        for line in Path("/proc/self/mountinfo").read_text().splitlines()),
                "nested mount under offline root")
    print("UNSPLIT 08    Measuring original Mint", flush=True)
    source = scan(src, sha(UUID(original_uuid).bytes))
    print("UNSPLIT 08    Measuring the offline copy", flush=True)
    copy = scan(dst, sha(UUID(copy_uuid).bytes))
    return checked_trees(dict(source=source, copy=copy))


def checked_trees(trees):
    require(isinstance(trees, dict) and trees.keys() == {"source", "copy"}, "wrong tree report")
    result = compare(**trees)
    require(all(result["checks"][k] == "same" for k in DIGESTS), "offline trees differ")
    return trees


def checked_record(record):
    require(isinstance(record, dict) and record.keys() == {"source", "copy", "before"},
            "wrong verification record")
    require(record["before"] is not None, "missing original observation")
    result = compare(**record)
    failed = [name for name in DIGESTS if result["checks"][name] != "same"]
    require(not failed, "copy differs in " + ", ".join(failed))
    require(result["checks"]["running_kernel"] != "changed", "baseline kernel changed")
    return record


def publish(folder, result):
    save(folder / "report.tmp", result)
    os.replace(folder / "report.tmp", folder / "report.json")
    print(display(result))


def finish(folder, after):
    require(after["role"] == "trial", "not a persistent Mint boot")
    if (folder / "trees.json").is_file():
        # Windows-only staging cannot supply a pre-migration Linux boot observation.
        result = compare(**checked_trees(load(folder / "trees.json")), after=after)
    elif (folder / "legacy").is_file():
        result = incomplete("This copy lacks measurements from before the first boot.", after)
    else:
        record = checked_record(load(folder / "evidence.json"))
        result = compare(**record, after=after)
    save(folder / "after.json", after)
    publish(folder, result)
    return result


def main():
    os.umask(0o077)
    if sys.argv[1:] == ["observe"]:
        try:
            finish(RUNTIME, boot_snapshot())
        except Exception:
            if not (RUNTIME / "report.json").exists():
                publish(RUNTIME, incomplete("Collection failed. Inspect unsplit-check.service."))
            raise
    elif len(sys.argv) == 3 and sys.argv[1] == "source":
        check_source(sys.argv[2], load("/verify/before.json"))
    elif len(sys.argv) == 4 and sys.argv[1] == "trees":
        save(Path("/tmp/trees.json"), measure(Path("/src"), Path("/newroot"), *sys.argv[2:]))
    elif len(sys.argv) == 6 and sys.argv[1] == "offline":
        record = offline(Path("/src"), Path(sys.argv[2]), sys.argv[3], sys.argv[4],
                         load("/verify/before.json"))
        save(Path(sys.argv[5]), record)
        print("PASS 08 - offline equivalence verified", flush=True)
    else:
        raise ValueError("unknown verification stage")


if __name__ == "__main__":
    main()
