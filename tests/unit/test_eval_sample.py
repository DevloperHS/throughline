"""Seeded stratified sample: stratification, disjoint dev draw, byte-identical output."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

from throughline.eval.config import QUESTION_TYPES, load_eval_config
from throughline.eval.sample import (
    allocate,
    build_sample,
    render,
    sample_document,
    write_sample_ids,
)
from throughline.ingest.corpus import Query

REPO = Path(__file__).resolve().parents[2]
COUNTS = {"comparison_query": 856, "inference_query": 816, "temporal_query": 583, "null_query": 301}


def fake_queries() -> list[Query]:
    out, i = [], 0
    for t, n in COUNTS.items():
        for _ in range(n):
            out.append(Query(index=i, text=f"q{i}", answer="Yes", question_type=t))
            i += 1
    return sorted(out, key=lambda q: (q.index * 7919) % 2556)  # file order must not matter


def test_allocation_is_proportional_and_exact():
    assert allocate(COUNTS, 200) == {
        "comparison_query": 67,
        "inference_query": 64,
        "temporal_query": 46,
        "null_query": 23,
    }
    assert sum(allocate(COUNTS, 30).values()) == 30
    assert allocate(COUNTS, 2556) == COUNTS


def test_sample_is_stratified_and_dev_is_disjoint():
    drawn = build_sample(fake_queries(), seed=7, size=200, dev_size=30)
    s, d = drawn["sample"], drawn["dev"]
    assert s["size"] == 200 and len(set(s["ids"])) == 200
    assert d["size"] == 30 and len(set(d["ids"])) == 30
    assert not set(s["ids"]) & set(d["ids"])
    assert s["counts"]["null_query"] == 23
    assert set(s["counts"]) == set(QUESTION_TYPES)
    assert s["ids"] == sorted(s["ids"])


def test_same_seed_same_ids_other_seed_differs():
    a = build_sample(fake_queries(), seed=7, size=200, dev_size=30)
    b = build_sample(list(reversed(fake_queries())), seed=7, size=200, dev_size=30)
    c = build_sample(fake_queries(), seed=8, size=200, dev_size=30)
    assert a == b
    assert a["sample"]["ids"] != c["sample"]["ids"]


def test_written_file_is_byte_identical(tmp_path):
    (tmp_path / "config").mkdir()
    shutil.copy(REPO / "config" / "workspaces.toml", tmp_path / "config" / "workspaces.toml")
    cfg = replace(load_eval_config(), root=tmp_path, queries="q.json", ids_file="out/ids.json")
    queries = fake_queries()
    doc = sample_document(queries, cfg, "abc")
    assert render(doc) == render(sample_document(queries, cfg, "abc"))
    assert render(doc).endswith("\n") and "\r" not in render(doc)
    (tmp_path / "q.json").write_text(
        json.dumps(
            [
                {"query": q.text, "answer": q.answer, "question_type": q.question_type}
                for q in queries
            ]
        ),
        encoding="utf-8",
    )
    first = write_sample_ids(cfg, check=False).read_bytes()
    second = write_sample_ids(cfg, check=False).read_bytes()
    assert first == second


def test_committed_sample_file_is_consistent():
    doc = json.loads((REPO / "data" / "sample_ids.json").read_text(encoding="utf-8"))
    cfg = load_eval_config()
    assert doc["seed"] == cfg.seed
    assert doc["sample"]["size"] == cfg.size == len(doc["sample"]["ids"]) == 200
    assert doc["dev"]["size"] == cfg.dev_size == len(doc["dev"]["ids"]) == 30
    assert sum(doc["sample"]["counts"].values()) == 200
    assert not set(doc["sample"]["ids"]) & set(doc["dev"]["ids"])
    assert (
        doc["dataset_sha256"] == "03cfb4926461f868684903aadc8024447bdda5bb3f6804741424cce338515bff"
    )
