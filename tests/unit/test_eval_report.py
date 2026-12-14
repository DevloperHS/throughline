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


QUOTA = "LLMError: daily quota exhausted for pinned model m; reset is 100s away"


def quota_row(system="graph", qid="q9", qtype="comparison_query"):
    return row(system=system, qid=qid, qtype=qtype, state="error", correct="0", calls="0",
               error=QUOTA, answer="", tokens_in="0", tokens_out="0")  # fmt: skip


def test_quota_error_is_not_run_and_other_errors_stay_wrong():
    assert report.is_not_run(quota_row())
    assert not report.is_not_run(row(state="error", correct="0", error="LLMError: bad json"))
    assert not report.is_not_run(row())
    rows = [
        row(qid="a", correct="1"),
        quota_row(qid="b"),
        row(qid="c", state="error", correct="0", error="ValueError: boom", tokens_in="0"),
    ]
    s = report.summarise(rows, "graph", "overall")
    assert (s["n"], s["correct"], s["not_run"], s["errors"]) == (2, 1, 1, 1)
    assert s["accuracy"] == 0.5  # not_run is not in the denominator
    assert s["tokens_in_mean"] == 50.0  # nor in the cost means


def test_mcnemar_exact_known_values():
    assert report.mcnemar_exact(0, 0) == 1.0
    assert report.mcnemar_exact(5, 5) == 1.0
    assert report.mcnemar_exact(10, 0) == pytest.approx(2 / 1024)
    assert report.mcnemar_exact(0, 10) == pytest.approx(2 / 1024)
    assert report.mcnemar_exact(8, 2) == pytest.approx(2 * 56 / 1024)  # P(X<=2), n=10
    assert report.mcnemar_exact(25, 15) == pytest.approx(0.15386, abs=1e-5)
    assert report.mcnemar_exact(1, 0) == 1.0  # capped at 1


def test_paired_view_uses_only_questions_both_completed():
    rows = [
        row(system="graph", qid="a", correct="1"), row(system="vector", qid="a", correct="1"),
        row(system="graph", qid="b", correct="1"), row(system="vector", qid="b", correct="0"),
        row(system="graph", qid="c", correct="0"), row(system="vector", qid="c", correct="1"),
        row(system="graph", qid="d", correct="0"), row(system="vector", qid="d", correct="0"),
        row(system="graph", qid="e", correct="1"), quota_row(system="vector", qid="e"),
        quota_row(system="graph", qid="f"), quota_row(system="vector", qid="f"),
    ]  # fmt: skip
    v = report.paired_view(rows)
    assert (v["n_paired"], v["graph_correct"], v["vector_correct"]) == (4, 2, 2)
    assert (v["both"], v["graph_only"], v["vector_only"], v["neither"]) == (1, 1, 1, 1)
    assert v["p_value"] == 1.0
    assert report.paired_ids(rows) == {"a", "b", "c", "d"}
    assert report.paired_view(rows, "null_query")["n_paired"] == 0


def test_generate_reports_coverage_and_writes_not_run(tmp_path):
    rows = [row(system=s, qid=f"q{i}") for s in ("graph", "vector") for i in range(3)]
    rows.append(quota_row(system="graph", qid="q3"))
    rows.append(quota_row(system="vector", qid="q3"))
    with (tmp_path / "questions.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    md = report.generate(
        tmp_path, mode="sample", cfg=load_eval_config(), ids=[f"q{i}" for i in range(4)],
        echo=False,
    )  # fmt: skip
    assert "3 of 4 questions completed by both systems; 1 not run because" in md
    assert "daily quota ran out" in md and "not_run.txt" in md
    assert "Claim: none" in md and "McNemar p=" in md
    text = (tmp_path / "not_run.txt").read_text(encoding="utf-8")
    assert "q3\tcomparison_query\tgraph,vector" in text and "q0" not in text.replace("# ", "")
    settings = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert settings["paired_n"] == 3 and settings["not_run"] == {"graph": 1, "vector": 1}


def test_null_recall_excludes_not_run():
    rows = [
        row(qid="a", qtype="null_query", correct="1", abstained="1", state="abstain"),
        quota_row(qid="b", qtype="null_query"),
    ]
    assert report.null_recall(rows, "graph") == (1, 1)
