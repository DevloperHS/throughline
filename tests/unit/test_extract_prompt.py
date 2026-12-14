from __future__ import annotations

import hashlib

from test_extract_support import fake_candidates, make_article

from throughline.graph.schema import ENTITY_TYPES, RELATION_TYPES
from throughline.ingest import analyse
from throughline.ingest.analyse import _Prep, build_prompt, response_schema


def _prep(i: int) -> _Prep:
    a = make_article(i)
    return _Prep(a, a.body, False, fake_candidates(a.body), i)


def test_prompt_lists_every_schema_relation_and_entity_type() -> None:
    prompt = build_prompt([_prep(1), _prep(2)])
    for t in RELATION_TYPES + ENTITY_TYPES:
        assert t in prompt
    assert "{{" not in prompt


def test_prompt_has_version_and_hash_of_the_template() -> None:
    prompt = build_prompt([_prep(1)])
    sha = hashlib.sha256(analyse.PROMPT_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert analyse.PROMPT_VERSION in prompt
    assert sha[:16] in prompt
    assert analyse.prompt_sha256() == sha


def test_prompt_numbers_articles_and_carries_candidates_and_date() -> None:
    prompt = build_prompt([_prep(1), _prep(2)])
    assert "=== ARTICLE 1 ===" in prompt and "=== ARTICLE 2 ===" in prompt
    assert "Acme Corp (Organization)" in prompt
    assert "Published: 2023-10-07" in prompt
    assert "2 numbered article" in prompt


def test_prompt_changes_when_the_template_changes(monkeypatch, tmp_path) -> None:
    before = build_prompt([_prep(1)])
    alt = tmp_path / "extract.v2.txt"
    alt.write_text(analyse.PROMPT_PATH.read_text(encoding="utf-8") + "\nExtra rule.\n")
    monkeypatch.setattr(analyse, "PROMPT_PATH", alt)
    assert build_prompt([_prep(1)]) != before


def test_response_schema_requires_exactly_n_articles_with_index() -> None:
    schema = response_schema(3)
    arts = schema["properties"]["articles"]
    assert arts["minItems"] == arts["maxItems"] == 3
    assert "article_index" in arts["items"]["required"]
    rel = arts["items"]["properties"]["relations"]["items"]["properties"]
    assert rel["type"]["enum"] == list(RELATION_TYPES)
