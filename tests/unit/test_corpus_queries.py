from pathlib import Path

from throughline.ingest.corpus import (
    count_by_type,
    load_queries,
    load_queries_report,
    parse_queries,
    select_examples,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
QUERIES = FIXTURES / "queries_small.json"


def test_counts_per_type():
    qs = load_queries(QUERIES)
    assert len(qs) == 10
    assert count_by_type(qs) == {
        "comparison_query": 2,
        "inference_query": 3,
        "temporal_query": 3,
        "null_query": 2,
    }


def test_ids_and_evidence():
    qs = load_queries(QUERIES)
    assert qs[0].id == "q0000"
    assert qs[0].evidence[0].url == "https://example.test/news/1"
    assert qs[0].evidence[0].fact == "Fixture fact 1."
    nulls = [q for q in qs if q.question_type == "null_query"]
    assert all(q.evidence == () for q in nulls)


def test_malformed_records_become_issues():
    load = parse_queries(
        [
            {"query": "ok", "answer": "a", "question_type": "weird", "evidence_list": [{"x": 1}]},
            {"answer": "no question"},
            None,
        ]
    )
    assert [q.text for q in load.queries] == ["ok"]
    assert sorted(i.kind for i in load.issues) == [
        "bad_evidence",
        "missing_query",
        "not_an_object",
        "unknown_question_type",
    ]


def test_report_matches_loader():
    assert len(load_queries_report(QUERIES).queries) == len(load_queries(QUERIES))


def test_select_examples_one_short_query_per_type():
    qs = load_queries(QUERIES)
    picked = select_examples(qs, seed=7)
    assert [q.question_type for q in picked] == [
        "comparison_query",
        "inference_query",
        "temporal_query",
    ]
    assert all(len(q.text) <= 200 and len(q.answer) <= 40 for q in picked)


def test_select_examples_deterministic_for_a_seed():
    qs = load_queries(QUERIES)
    assert select_examples(qs, seed=3) == select_examples(list(reversed(qs)), seed=3)
    assert select_examples(qs, seed=3) == select_examples(qs, seed=3)


def test_select_examples_seed_changes_choice_on_a_big_pool():
    pool = [
        {"query": f"q{i}", "answer": "Yes", "question_type": "comparison_query"} for i in range(50)
    ]
    qs = parse_queries(pool).queries
    picks = {select_examples(qs, seed=s, types=["comparison_query"])[0].index for s in range(10)}
    assert len(picks) > 1


def test_select_examples_falls_back_to_shortest_when_nothing_is_short():
    qs = parse_queries(
        [
            {"query": "x" * 300, "answer": "a", "question_type": "temporal_query"},
            {"query": "y" * 250, "answer": "a", "question_type": "temporal_query"},
        ]
    ).queries
    assert select_examples(qs, seed=1, types=["temporal_query"])[0].text == "y" * 250


def test_config_examples_match_the_dataset_when_raw_data_present():
    """Dataset-derived examples (query_index >= 0) are the exact dataset question and gold answer;
    hand-written ones use query_index -1 (D-210)."""
    import tomllib

    import pytest

    root = Path(__file__).resolve().parents[2]
    raw = root / "data" / "raw" / "MultiHopRAG.json"
    if not raw.exists():
        pytest.skip("raw queries not downloaded")
    cfg = tomllib.loads((root / "config" / "workspaces.toml").read_text(encoding="utf-8"))
    questions = cfg["workspace"][0]["examples"]["questions"]
    by_index = {q.index: q for q in load_queries(raw)}
    assert sum(q["query_index"] >= 0 for q in questions) >= 2
    for q in questions:
        if q["query_index"] < 0:
            assert q["question_type"] in {"story_query", "unanswerable_query"}
            continue
        d = by_index[q["query_index"]]
        assert q["question"] == d.text and q["gold_answer"] == d.answer
        assert q["question_type"] == d.question_type
