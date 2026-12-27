"""Check every decision transition and the ordered policy against Lean."""
import sys

from manager.equivalence import POLICY, STATES, VERDICTS, advance
from manager.plan import require


def compare(lines):
    expected = [f"field|{key}|{rule}" for key, rule in POLICY.items()]
    for v in VERDICTS:
        for rule in ("same", "expected"):
            for observed in STATES:
                expected.append(f"step|{v}|{rule}|{observed}|{advance(v, rule, observed)}")
    require([row.rstrip("\n") for row in lines] == expected, "Lean and Python verification policies differ")
    print(f"PASS {len(POLICY)} equivalence checks and {len(expected) - len(POLICY)} Lean/Python transitions")


if __name__ == "__main__":
    compare(sys.stdin)
