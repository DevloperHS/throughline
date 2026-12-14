"""Report math: Wilson interval, percentiles on uncached calls only, summary files."""

from __future__ import annotations

import csv
import json
from dataclasses import replace

import pytest

from throughline.eval import report
from throughline.eval.config import load_eval_config
from throughline.eval.runner import COLUMNS


def row(system="graph", qid="q0", qtype="comparison_query", **kw):
    base = dict.fromkeys(COLUMNS, "")
    base.update(
        id=qid, type=qtype, question="?", gold="Yes", system=system, answer="Yes", correct="1",
        abstained="0", state="answered", tokens_in="100", tokens_out="10", seconds_llm="2.0",
        seconds_wall="3.0", calls="1", cache_hit="0", model="m", evidence_hit="1/2",
        prompt_version="answer.v1",
    )  # fmt: skip
    base.update(kw)
    return base


def test_wilson_interval_known_values():
    lo, hi = report.wilson(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3) and hi == pytest.approx(0.5962, abs=1e-3)
    assert report.wilson(0, 0) == (0.0, 0.0)
    lo, hi = report.wilson(10, 10)
    assert hi == pytest.approx(1.0) and lo == pytest.approx(0.7225, abs=1e-3)
    assert report.wilson(0, 10)[0] == 0.0


def test_percentile_interpolates():
    assert report.percentile([], 50) is None
    assert report.percentile([5.0], 95) == 5.0
    assert report.percentile([1, 2, 3, 4], 50) == 2.5
    assert report.percentile([1, 2, 3, 4, 5], 95) == pytest.approx(4.8)


def test_latency_counts_only_uncached_calls():
    rows = [
        row(qid="a", seconds_wall="10", seconds_llm="8"),
        row(qid="b", seconds_wall="20", seconds_llm="18"),
        row(qid="c", seconds_wall="0.05", seconds_llm="0", calls="0", cache_hit="1"),
        row(qid="d", seconds_wall="0.04", seconds_llm="0", calls="0", cache_hit="0"),  # no LLM call
    ]
    s = report.summarise(rows, "graph", "overall")
    assert s["uncached_n"] == 2 and s["wall_p50"] == 15.0 and s["llm_p50"] == 13.0
    assert s["cached_n"] == 1 and s["cached_wall_p50"] == 0.05


def test_summary_counts_errors_wrong_and_abstain_precision():
    rows = [
        row(qid="a", qtype="null_query", abstained="1", state="abstain", correct="1"),
        row(qid="b", qtype="comparison_query", abstained="1", state="abstain", correct="0"),
        row(qid="c", state="error", correct="0", calls="0"),
        row(qid="d", correct="1"),
    ]
    s = report.summarise(rows, "graph", "overall")
    assert (s["n"], s["correct"], s["errors"]) == (4, 2, 1)
    assert s["abstain_rate"] == 0.5 and s["abstain_precision"] == 0.5
    assert s["evidence_hit_rate"] == 0.5  # 4 of 8 gold urls over rows with evidence_hit
    assert report.null_recall(rows, "graph") == (1, 1)


def test_list_price_is_none_without_a_price():
    rows = [row()]
    assert report.list_price(rows, "graph", {}) is None
    assert report.list_price(rows, "graph", {"m": (1.0, 2.0)}) == pytest.approx(0.00012)


def test_generate_writes_files_and_honesty_note(tmp_path):
    rows = [row(system=s, qid=f"q{i}") for s in ("graph", "vector") for i in range(3)]
    with (tmp_path / "questions.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    cfg = replace(load_eval_config(), prices={})
    md = report.generate(tmp_path, mode="sample", cfg=cfg, ids=["q0", "q1", "q2"], echo=False)
    assert "no official train/test split" in md.lower().replace("\n", " ")
    assert "n/a" in md and "$0.00" in md and "Claim: none" in md
    assert "Seed" in md and "answer.v1 sha256:" in md
    settings = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert settings["vector_k"] == cfg.k and settings["mode"] == "sample"
    with (tmp_path / "summary.csv").open(encoding="utf-8", newline="") as fh:
        got = list(csv.DictReader(fh))
    assert got[0]["system"] == "graph" and len(got) == 10
