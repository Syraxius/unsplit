"""Seeded interruption campaign for the desktop generation manager, tiny files only."""
import argparse
from collections import Counter
import os
from pathlib import Path
import random
import tempfile

from manager import store
from manager.plan import require

CUTS = ("clone-disk", "clone-firmware", "clone-menu", "clone-tpm", "write",
        "receipt", "pending", "switch", "rollback-pending", "rollback-switch")


def inject(db, cut, prior, payload):
    def stop(point):
        if cut == point:
            os._exit(71)

    rollback = cut.startswith("rollback")
    clone, write, replace = store.clone, store.durable_write, os.replace

    def copy(source, target):
        clone(source, target)
        name = str(source.relative_to(db.root / prior["id"]))
        stop(CUTS[store.BASE.index(name)])

    def save(path, content):
        write(path, content)
        stop("receipt" if path.name == "RECEIPT" else
             "rollback-pending" if rollback else "pending")

    def switch(source, target):
        replace(source, target)
        stop("rollback-switch" if rollback else "switch")

    store.clone, store.durable_write, os.replace = copy, save, switch
    with db.locked():
        if rollback:
            db.recover(rollback=True)
        else:
            folder = db.new(prior)
            (folder / "disk.raw").write_bytes(payload)
            stop("write")
            db.publish(folder, "dual", prior)
    os._exit(99)


def campaign(iterations, seed=20261220):
    require(1 <= iterations <= 10000, "invalid count")
    counts = Counter()
    randomizer = random.Random(seed)
    with tempfile.TemporaryDirectory(prefix="unsplit-generation-cuts-") as directory:
        db = store.Store(Path(directory).resolve() / "fixture")
        with db.locked(create=True):
            base = db.new()
            for name in store.BASE:
                (base / name).write_bytes(os.urandom(512))
            db.publish(base, "ubuntu")
            first = db.current()
            second = db.new(first)
            (second / "disk.raw").write_bytes(b"mint")
            db.publish(second, "dual", first)
            initial = db.current()
        for _ in range(iterations):
            cut = randomizer.choice(CUTS)
            payload = randomizer.randbytes(randomizer.randrange(64, 4097))
            pid = os.fork()
            if pid == 0:
                try:
                    inject(db, cut, initial, payload)
                except BaseException:
                    os._exit(101)
            require(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 71, "cut not reached")
            with db.locked():
                result = db.recover()
                if cut == "switch":
                    new = db.folder(result["id"])
                    require(result["previous"] == initial["id"] and
                            (new / "disk.raw").read_bytes() == payload, "torn commit")
                else:
                    require(result == (first if cut == "rollback-switch" else initial),
                            "failed recovery")
                db.verify(initial["id"])
                db.activate(initial["id"])
            counts[cut] += 1
    print("PASS", iterations, "desktop manager writer exits, seed", seed)
    for cut in CUTS:
        print(cut, counts[cut])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1000)
    campaign(parser.parse_args().count)
