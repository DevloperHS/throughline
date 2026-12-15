"""Recompute the headline benchmark numbers from benchmark/results/questions.csv (stdlib only).

Thin wrapper over scripts/check_results.py (csv module and exact fractions, no throughline code).
Prints the recomputed numbers, then PASS when summary.csv agrees and FAIL otherwise.

    python benchmark/check_results.py [results_dir]     # default: benchmark/results
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results"
    script = HERE.parent / "scripts" / "check_results.py"
    sys.argv = [str(script), str(results)]
    try:
        runpy.run_path(str(script), run_name="__main__")
        code = 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    print("PASS" if code == 0 else "FAIL", "-", results)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
