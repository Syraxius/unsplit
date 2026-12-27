"""Check concrete arithmetic used by the preview against the executable Lean model."""
from pathlib import Path
import subprocess
import sys

from manager.plan import staging, require
from manager.reclaim import create_layout, relocated


def compare(rows):
    inputs, expected = [], []
    for index, row in enumerate(rows):
        used, inodes, free, budget, deficit, start, old, inner, outer, target = map(int, row.split())
        require(budget == staging(used, inodes) and max(0, budget - free) == deficit,
                "staging discrepancy")
        layout = create_layout()
        pos = 0
        for n in range(1, 8):
            length = {1: 1024, 2: 1024, 3: index+1, 5: index+3}.get(n, 512)
            layout[n] = (pos, length, *layout[n][2:])
            pos += length
        require(relocated(layout)[4][0] == start, "recovery offset discrepancy")
        inputs.append(f"{old} {inner} {outer}\n")
        expected.append(str(target))
    require(len(inputs) == 256, "incomplete vector run")
    # Execute just the three arithmetic lines, without any mounts or device access.
    guard = (Path(__file__).resolve().parents[1] / "research/bridge/guard").read_text()
    lines = guard[guard.index("    target=$"):guard.index("    if test \"$target\" -gt 0;")].splitlines()
    require(len(lines) == 3, "revisit guard arithmetic extraction")
    script = "while read -r old inner outer; do\n" + "\n".join(lines) + '\n echo "$target"\ndone'
    actual = subprocess.check_output(["sh", "-eu", "-c", script], input="".join(inputs), text=True)
    require(actual.splitlines() == expected, "shell reserve target disagrees with Lean")
    print("PASS 256 Lean/Python staging and partition comparisons")
    print("PASS 256 Lean/shell reserve comparisons")


if __name__ == "__main__":
    compare(sys.stdin)
