"""Recompute the headline eval numbers from data/results/questions.csv with no throughline code.

A second, independent implementation (csv module, exact fractions for McNemar) used to check
`python -m throughline.eval.report`. Prints the numbers; exits 1 when summary.csv disagrees.
Usage: python scripts/check_results.py [results_dir]
"""

from __future__ import annotations

import csv
import math
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

QUOTA = "LLMError: daily quota exhausted"


def main() -> int:
    d = Path(sys.argv[1] if len(sys.argv) > 1 else "data/results")
    last = {}
    for r in csv.DictReader((d / "questions.csv").open(encoding="utf-8", newline="")):
        last[(r["id"], r["system"])] = r  # last row per pair wins
    run = {
        k: r
        for k, r in last.items()
        if not (r["state"] == "error" and r["error"].startswith(QUOTA))
    }
    print(f"pairs {len(last)}, run {len(run)}, not_run {len(last) - len(run)}")
    for sysname in ("graph", "vector"):
        rs = [r for (i, s), r in run.items() if s == sysname]
        print(sysname, "correct", sum(int(r["correct"]) for r in rs), "of", len(rs))
        by = defaultdict(lambda: [0, 0])
        for r in rs:
            by[r["type"]][0] += int(r["correct"])
            by[r["type"]][1] += 1
        print("  ", dict(sorted(by.items())))
    ids = {i for i, _ in last}
    both = [i for i in ids if (i, "graph") in run and (i, "vector") in run]
    g = {i: int(run[(i, "graph")]["correct"]) for i in both}
    v = {i: int(run[(i, "vector")]["correct"]) for i in both}
    b = sum(1 for i in both if g[i] and not v[i])
    c = sum(1 for i in both if v[i] and not g[i])
    n = b + c
    p = min(Fraction(1), 2 * Fraction(sum(math.comb(n, k) for k in range(min(b, c) + 1)), 2**n))
    print(
        f"paired {len(both)}: graph {sum(g.values())}, vector {sum(v.values())}, "
        f"both {sum(1 for i in both if g[i] and v[i])}, graph_only {b}, vector_only {c}, "
        f"neither {sum(1 for i in both if not g[i] and not v[i])}, mcnemar p={float(p):.6f}"
    )
    bad = 0
    for row in csv.DictReader((d / "summary.csv").open(encoding="utf-8", newline="")):
        if row["slice"] != "overall":
            continue
        rs = [r for (i, s), r in run.items() if s == row["system"]]
        ok = int(row["n"]) == len(rs) and int(row["correct"]) == sum(int(r["correct"]) for r in rs)
        bad += not ok
        print("summary.csv", row["system"], "OK" if ok else "MISMATCH")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
