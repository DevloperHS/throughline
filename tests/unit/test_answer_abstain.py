from throughline.answer.abstain import (
    MESSAGE,
    REASON_NO_EVIDENCE,
    build_abstain,
    content_words,
    missing_terms,
)


def test_content_words_drop_stopwords_and_duplicates():
    assert content_words("What is the weather on Mars? Mars's weather!") == ["weather", "mars"]


def test_missing_terms_are_question_words_absent_from_evidence():
    got = missing_terms(
        "Who is the CEO of Zorblax Industries?",
        ["Acme named a new CEO", "Industries news"],
    )
    assert got == ["zorblax"]


def test_build_abstain_keeps_contract_and_adds_missing_terms():
    p = build_abstain(
        REASON_NO_EVIDENCE,
        missing=["foo"],
        related=[{"title": "T", "url": "u1", "outlet": "O", "published_at": "2023-10-01"}],
        question="Tell me about foo and bar",
        evidence_texts=["nothing relevant"],
        note="n",
    )
    assert p["reason"] == REASON_NO_EVIDENCE
    assert p["message"] == MESSAGE
    assert p["missing_terms"] == ["foo", "bar"]
    assert p["missing"] == p["missing_terms"]
    assert p["related"] == [
        {"title": "T", "outlet": "O", "url": "u1", "published_at": "2023-10-01"}
    ]
    assert p["note"] == "n"


def test_related_capped_at_five_and_deduplicated():
    rel = [{"title": f"t{i}", "url": f"u{i % 7}"} for i in range(12)]
    p = build_abstain("r", related=rel)
    assert len(p["related"]) == 5
    assert len({r["url"] for r in p["related"]}) == 5
    assert set(p["related"][0]) == {"title", "outlet", "url", "published_at"}


def test_defaults_without_question():
    p = build_abstain("r")
    assert p["missing_terms"] == [] and p["related"] == []
