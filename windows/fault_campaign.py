"""Kill a small, isolated checkpoint writer at reproducible operation boundaries."""
import argparse
from collections import Counter
import os
from pathlib import Path
import random
import tempfile
import traceback

import checkpoints as cp
from fixture import require

CUTS = ("directory", "owner", "clone", "payload", "data-sync", "next", "swap",
        "commit", "rollback-next", "rollback-swap")
INTERRUPTED = 71


def inject(store, cut, old, payload):
    write, replace, clone, digest = cp.durable_write, os.replace, cp.clone, cp.digest

    def stop(label):
        if cut == label:
            os._exit(INTERRUPTED)

    def mark(path, content):
        if path.name == "OWNER":
            stop("directory")
        write(path, content)
        if path.name == "OWNER":
            stop("owner")
        if path.name == "NEXT":
            stop("rollback-next" if rolling_back else "next")

    def swap(src, dst):
        replace(src, dst)
        stop("rollback-swap" if rolling_back else "swap")

    def copy(src, dst):
        clone(src, dst)
        stop("clone")

    def sync(path, **kwargs):
        data = digest(path, **kwargs)
        if kwargs.get("sync"):
            stop("data-sync")
        return data

    cp.durable_write, os.replace, cp.clone, cp.digest = mark, swap, copy, sync
    rolling_back = cut.startswith("rollback-")
    if rolling_back:
        store.rollback()
    else:
        stage = store.fork(old["active"])
        (stage / "disk.raw").write_bytes(payload)
        stop("payload")
        store.commit(stage, "dual", "c" * 64, old)
        stop("commit")
    raise AssertionError("injection point was not reached")


def campaign(count, seed):
    rng = random.Random(seed)
    stats = Counter()
    with tempfile.TemporaryDirectory(prefix="unsplit-faults-") as temp:
        root = Path(temp) / "machine"
        with cp.Store(root).locked(create=True) as store:
            (root / "maintenance.raw").write_bytes(b"simulated media")
            first = store.new()
            (first / "disk.raw").write_bytes(b"base")
            (first / "fallback.efi").write_bytes(b"synthetic")
            (first / "tpm").mkdir()
            (first / "tpm/tpm2-00.permall").write_bytes(b"simulated")
            store.commit(first, "dual", "a" * 64)
            old = store.current()
            second = store.fork(old["active"])
            (second / "disk.raw").write_bytes(b"second")
            store.commit(second, "dual", "b" * 64, old)
        for i in range(count):
            cut = rng.choice(CUTS)
            payload = rng.randbytes(rng.randint(32, 8192))
            with cp.Store(root).locked() as store:
                old = store.current()
            pid = os.fork()
            if not pid:
                try:
                    with cp.Store(root).locked() as child:
                        inject(child, cut, old, payload)
                except BaseException:
                    traceback.print_exc()
                os._exit(2)
            _, status = os.waitpid(pid, 0)
            require(os.waitstatus_to_exitcode(status) == INTERRUPTED, f"writer failed at {cut}")
            with cp.Store(root).locked() as fresh:
                fresh.recover()
                now = fresh.current()
                active = fresh.verify(now["active"])
                fresh.verify(now["previous"])
                if cut in ("swap", "commit", "rollback-swap"):
                    require(now["serial"] == old["serial"] + 1 and now["previous"] == old["active"],
                            "wrong retained generation")
                    if cut == "rollback-swap":
                        require(now["active"] == old["previous"], "wrong rollback")
                    else:
                        require((active / "disk.raw").read_bytes() == payload, "wrong payload")
                else:
                    require(now == old, f"premature publish at iteration {i}")
                require(not fresh.garbage(now) and not (root / "NEXT").exists()
                        and not list(root.glob(".creating-*")), "unclean recovery")
            stats[cut] += 1
    print(f"PASS {count} checkpoint writer exits, seed={seed}")
    for cut in CUTS:
        print(cut, stats[cut])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--count", type=int, default=1000)
    p.add_argument("--seed", type=int, default=20261220)
    args = p.parse_args()
    if not 1 <= args.count <= 100000:
        p.error("count must be between 1 and 100000")
    campaign(args.count, args.seed)
