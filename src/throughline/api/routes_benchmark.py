"""``GET /api/benchmark``: the committed benchmark summary, read-only (D-150).

Reads ``data/results/summary.csv`` and ``settings.json`` and answers with the accuracy table
and the honesty note. No model call, no graph call, no database.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from throughline.api.errors import ApiError

RESULTS_DIR = Path(__file__).resolve().parents[3] / "data" / "results"

router = APIRouter(prefix="/api")

_SLICE_ORDER = ["overall", "comparison_query", "inference_query", "temporal_query", "null_query"]


def _f(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def _i(value: str | None) -> int:
    f = _f(value)
    return int(f) if f is not None else 0


def load_benchmark(results_dir: Path = RESULTS_DIR) -> dict[str, Any]:
    csv_path = results_dir / "summary.csv"
    settings_path = results_dir / "settings.json"
    if not csv_path.is_file() or not settings_path.is_file():
        raise ApiError(404, "benchmark_not_found", "No benchmark results are stored yet.")
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            rows.append(
                {
                    "system": r["system"],
                    "slice": r["slice"],
                    "n": _i(r.get("n")),
                    "correct": _i(r.get("correct")),
                    "accuracy": _f(r.get("accuracy")),
                    "wilson_lo": _f(r.get("wilson_lo")),
                    "wilson_hi": _f(r.get("wilson_hi")),
                    "not_run": _i(r.get("not_run")),
                    "abstain_rate": _f(r.get("abstain_rate")),
                    "tokens_in_mean": _f(r.get("tokens_in_mean")),
                    "wall_p50": _f(r.get("wall_p50")),
                    "wall_p95": _f(r.get("wall_p95")),
                }
            )
    rows.sort(
        key=lambda r: (
            _SLICE_ORDER.index(r["slice"]) if r["slice"] in _SLICE_ORDER else 99,
            r["system"] != "graph",
        )
    )
    paired = settings.get("paired_overall") or {}
    not_run = settings.get("not_run") or {}
    done = int(settings.get("paired_n") or 0)
    total = int(settings.get("questions") or 0)
    note = (
        f"Partial run: {done} of {total} sample questions were completed by both systems "
        f"(the free daily quota of the pinned model ran out). "
    )
    if paired:
        p = paired.get("p_value")
        note += (
            f"Graph got {paired.get('graph_correct')} right and vector RAG "
            f"{paired.get('vector_correct')}; the difference is not statistically significant"
            + (f" (exact McNemar p = {p:.2f})" if isinstance(p, float) else "")
            + ". "
        )
    note += (
        "This is not a claim that the graph beats vector RAG. One prompt, one pass, "
        "a free-tier model, and no official train and test split."
    )
    return {
        "model": settings.get("model"),
        "mode": settings.get("mode"),
        "date": settings.get("date"),
        "questions": total,
        "paired_n": done,
        "not_run": not_run,
        "paired_overall": paired or None,
        "rows": rows,
        "honesty_note": note,
        "source": "data/results/summary.csv",
        "report": "docs/results.md",
    }


@router.get("/benchmark")
def get_benchmark() -> dict[str, Any]:
    return load_benchmark()
