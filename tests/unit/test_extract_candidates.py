from __future__ import annotations

import pytest

from throughline.ingest import candidates as c
from throughline.ingest.candidates import Candidate, candidates_from_entities, find_candidates


def test_possessive_and_case_variants_are_one_candidate() -> None:
    ents = [
        ("Alameda Research’s", "ORG"),
        ("Alameda Research", "ORG"),
        ("alameda research", "ORG"),
        ("the Alameda Research", "ORG"),
    ]
    assert candidates_from_entities(ents) == [Candidate("Alameda Research", "Organization")]


def test_dates_numbers_and_junk_are_dropped() -> None:
    ents = [
        ("October 4", "DATE"),
        ("$699", "MONEY"),
        ("12", "CARDINAL"),
        ("2023", "GPE"),
        ("He", "PERSON"),
        ("x", "ORG"),
        ("Tim Cook", "PERSON"),
    ]
    assert candidates_from_entities(ents) == [Candidate("Tim Cook", "Person")]


def test_labels_map_to_graph_types() -> None:
    ents = [
        ("Apple", "ORG"),
        ("Pixel 8", "PRODUCT"),
        ("Paris", "GPE"),
        ("GDPR", "LAW"),
        ("Olympics", "EVENT"),
        ("Ann Lee", "PERSON"),
    ]
    got = {x.name: x.label for x in candidates_from_entities(ents)}
    assert got == {
        "Apple": "Organization",
        "Pixel 8": "Product",
        "Paris": "Place",
        "GDPR": "Law",
        "Olympics": "Event",
        "Ann Lee": "Person",
    }


def test_surname_fragment_of_a_longer_name_is_dropped() -> None:
    ents = [("Faith Hill", "PERSON"), ("Hill", "PERSON"), ("Hill", "PERSON")]
    assert [x.name for x in candidates_from_entities(ents)] == ["Faith Hill"]


def test_most_frequent_first_and_list_is_capped() -> None:
    ents = [("Rare Co", "ORG")] + [("Common Co", "ORG")] * 3
    assert candidates_from_entities(ents)[0].name == "Common Co"
    many = [(f"Company {chr(97 + i % 26)}{chr(97 + i // 26)}", "ORG") for i in range(100)]
    assert len(candidates_from_entities(many)) == c.MAX_CANDIDATES


def test_empty_text_needs_no_model() -> None:
    assert find_candidates("   ") == []


def test_missing_model_gives_a_clear_error(monkeypatch) -> None:
    pytest.importorskip("spacy")

    monkeypatch.setattr(c, "_nlp", None)
    monkeypatch.setattr(c, "MODEL_NAME", "no_such_model_xyz")
    with pytest.raises(c.CandidatesUnavailable, match="spacy download"):
        find_candidates("Apple bought a company.")


@pytest.mark.spacy
def test_real_spacy_finds_entities() -> None:
    got = {x.name: x.label for x in find_candidates("Tim Cook said Apple opened a store in Paris.")}
    assert got.get("Tim Cook") == "Person"
    assert got.get("Apple") == "Organization"
    assert got.get("Paris") == "Place"
