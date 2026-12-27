"""Small buffered I/O comparison on a disposable file. No raw disks or elevated access."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import statistics
import tempfile
import time

MIB = 1024 ** 2
BLOCKS = {"sequential": MIB, "random": 4096}
SCHEMA = "unsplit.buffered.v1"
ROUNDS = 5


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def measure(base, side, *, size=32 * MIB):
    require(base.is_absolute() and base.resolve(strict=True) == base and base.is_dir(),
            "use a direct absolute path to a scratch directory")
    require(shutil.disk_usage(base).free >= size + 1024 * MIB, "insufficient space")
    require(side in ("native", "unsplit") and size >= MIB and size % MIB == 0,
            "invalid measurement parameters")
    source = random.Random(20261220)
    # Materialize the dataset before timing. Distinct data per pass avoids
    # measuring a no-op write optimization against identical contents.
    values = {}
    with tempfile.TemporaryDirectory(prefix="unsplit-io-", dir=base) as private:
        with (Path(private) / "work").open("x+b", buffering=0) as f:
            for mode, block in BLOCKS.items():
                offsets = list(range(0, size, block))
                for _ in range(ROUNDS):
                    if mode == "random":
                        source.shuffle(offsets)
                    payload = memoryview(source.randbytes(size))
                    for operation in ("write", "read"):
                        data = payload if operation == "write" else memoryview(bytearray(size))
                        io = f.write if operation == "write" else f.readinto
                        start = time.perf_counter_ns()
                        for pos in offsets:
                            if mode == "random" or pos == 0:
                                f.seek(pos)
                            require(io(data[pos:pos + block]) == block, "short I/O")
                        if operation == "write":
                            os.fsync(f.fileno())
                        ns = time.perf_counter_ns() - start
                        require(ns > 0, "timer resolution too low")
                        values.setdefault(mode + "_" + operation, []).append(ns)
                    require(hashlib.sha256(payload).digest() == hashlib.sha256(data).digest(),
                            "readback mismatch")
    return dict(schema=SCHEMA, side=side, os=os.name, bytes=size, nanoseconds=values,
                buffered=True, verified=True, production_qualification=False)


def compare(native, trial):
    expected = {mode + "_" + op for mode in BLOCKS for op in ("read", "write")}
    for item, side in ((native, "native"), (trial, "unsplit")):
        require(isinstance(item, dict) and item.get("schema") == SCHEMA and
                item.get("side") == side and item.get("os") in ("nt", "posix") and
                item.get("os") == native.get("os") and item.get("verified") is True and
                item.get("buffered") is True and item.get("bytes") == 32 * MIB and
                isinstance(item.get("nanoseconds"), dict) and set(item["nanoseconds"]) == expected,
                "incompatible reports")
    output = {}
    for label in sorted(expected):
        pair = {}
        for item in (native, trial):
            samples = item["nanoseconds"][label]
            require(type(samples) is list and len(samples) == ROUNDS and
                    all(type(x) is int and 0 < x < 2**63 for x in samples), "invalid sample")
            rates = [32e9 / x for x in samples]
            pair[item["side"]] = dict(median_mib_s=statistics.median(rates),
                                      slowest_mib_s=min(rates), fastest_mib_s=max(rates),
                                      worst_run_ms=max(samples) / 1e6)
        pair["median_ratio"] = pair["unsplit"]["median_mib_s"] / pair["native"]["median_mib_s"]
        output[label] = pair
    return dict(workloads=output, buffered=True, production_qualification=False)


def read(path):
    require(path.is_file() and path.stat().st_size <= 65536, "small regular JSON file required")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="action")
    run = commands.add_parser("measure")
    run.add_argument("side", choices=["native", "unsplit"])
    run.add_argument("directory", type=Path)
    report = commands.add_parser("compare")
    report.add_argument("native", type=Path)
    report.add_argument("unsplit", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "compare":
            result = compare(read(args.native), read(args.unsplit))
        else:
            result = measure(args.directory, args.side)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
