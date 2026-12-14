"""Answer prompt: versioned, hashed into the cache key, single-pass placeholders."""

from __future__ import annotations

from throughline.answer.config import AnswerConfig, load_answer_config
from throughline.answer.prompt import (
    EvidenceLine,
    build_prompt,
    prompt_id,
    prompt_sha256,
    render_problems,
)


def lines():
    return [
        EvidenceLine(
            1, 'TechCrunch, 2023-10-07, "Acme buys Beta"', "Acme Corp acquired\nBeta Inc."
        ),
        EvidenceLine(4, "https://x.test", "Ann -[CEO_OF]-> Acme"),
    ]


def test_prompt_starts_with_version_and_hash_and_numbers_are_kept():
    p = build_prompt("answer.v1", "Who bought Beta?", lines())
    first = p.splitlines()[0]
    assert first == prompt_id("answer.v1") and first.startswith("answer.v1 sha256:")
    assert first.endswith(prompt_sha256("answer.v1")[:16])
    assert "Question: Who bought Beta?" in p
    assert '[1] (TechCrunch, 2023-10-07, "Acme buys Beta")\nAcme Corp acquired Beta Inc.' in p
    assert "[4] (https://x.test)\nAnn -[CEO_OF]-> Acme" in p
    assert "{{" not in p
    assert "Insufficient information." in p and "word by word" in p


def test_placeholders_in_the_question_are_not_expanded():
    p = build_prompt("answer.v1", "What is {{EVIDENCE}}?", lines())
    assert "Question: What is {{EVIDENCE}}?" in p


def test_retry_section_lists_each_problem():
    problems = [
        {"kind": "uncited", "sentence": "Acme won."},
        {"kind": "unknown", "numbers": [7, 9]},
        {
            "kind": "unsupported",
            "sentence": "Ann leads Acme [1].",
            "cited": [1],
            "missing": ["leads"],
        },
    ]
    p = build_prompt("answer.v1", "q", lines(), previous="Old answer.", problems=problems)
    assert "Previous answer: Old answer." in p
    assert 'No citation number: "Acme won."' in p
    assert "[7], [9] is not in the evidence" in p
    assert "[1], but these words are not in the cited item: leads" in p
    assert "Quote the cited evidence closely" in p
    assert render_problems(None, []) == ""
    assert "Previous answer" not in build_prompt("answer.v1", "q", lines())


def test_config_file_loads_and_matches_defaults():
    cfg = load_answer_config()
    assert cfg.prompt_version == "answer.v1" and cfg.role == "answer"
    assert cfg.max_output_tokens == 120 and cfg.temperature == 0.0
    assert cfg.context_budget_tokens == 4000 and cfg.k >= 1 and cfg.path_max_nodes == 8
    assert "passage" in cfg.kinds
    assert cfg.rerank == "lexical"
    # no invented prices
    assert cfg.prices == {} and cfg.list_price("gemma-4-31b-it", 1000, 100) is None
    assert AnswerConfig().context_budget_tokens == 4000


def test_list_price_from_a_configured_table(tmp_path):
    p = tmp_path / "a.toml"
    p.write_text(
        '[price."m"]\ninput_per_million = 1.0\noutput_per_million = 2.0\n'
        '[retrieval]\nrerank = "lexical"\n',
        encoding="utf-8",
    )
    cfg = load_answer_config(p)
    assert cfg.list_price("m", 1_000_000, 500_000) == 2.0 and cfg.rerank == "lexical"
