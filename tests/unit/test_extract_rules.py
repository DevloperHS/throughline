"""Extraction rules v3 (D-140): one test per rule, with the spot-check's concrete examples."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import pytest
from test_extract_support import fake_candidates, make_article, reply
from test_llm_support import make_client

from throughline.ingest.analyse import ArticleExtraction, analyse_articles
from throughline.ingest.candidates import Candidate
from throughline.ingest.quota import IngestConfig, load_ingest_config
from throughline.ingest.rules import (
    check_rules_version,
    decide_date,
    guard_single_valued,
    has_ceo_wording,
    marks_former_role,
)
from throughline.llm.providers.fake import FakeProvider

PUB = datetime(2023, 10, 22, 12, 0, tzinfo=UTC)


def extract(tmp_path, body, entities, relations, version, *, published=PUB):
    """Run one article through analyse_articles with a scripted reply."""
    item = {"article_index": 1, "entities": entities, "relations": relations}
    provider = FakeProvider(responder=lambda call: reply(item))
    client, _, _ = make_client(tmp_path / uuid.uuid4().hex, provider)  # own cache per call
    art = make_article(1, body=body, published_at=published)
    cands = [Candidate(e["name"], e["type"]) for e in entities]
    out = analyse_articles(
        [art], client=client, pack=1, candidates=lambda _t: cands, rules_version=version
    )
    return out[0]


def rel(frm, typ, to, quote, date=""):
    return {"from": frm, "type": typ, "to": to, "quote": quote, "date": date}


P, ORG = "Person", "Organization"


# --- version plumbing -------------------------------------------------------------------------
def test_unknown_version_rejected() -> None:
    with pytest.raises(ValueError):
        check_rules_version("v9")
    assert check_rules_version(" V3 ") == "v3"


def test_config_file_selects_v3_and_default_is_v2(tmp_path) -> None:
    assert IngestConfig().rules_version == "v2"
    assert load_ingest_config().rules_version == "v3"  # the committed config/ingest.toml
    bad = tmp_path / "ingest.toml"
    bad.write_text('[extraction]\nrules_version = "v2"\n', encoding="utf-8")
    assert load_ingest_config(bad).rules_version == "v2"


# --- (1) CEO_OF --------------------------------------------------------------------------------
def test_ceo_wording_is_word_match() -> None:
    assert has_ceo_wording("said Acme CEO Ann Lee")
    assert has_ceo_wording("the Chief Executive Officer of Acme")
    assert has_ceo_wording("co-CEO Ann")
    assert not has_ceo_wording("Chief Soccer Officer and Sporting Director")
    assert not has_ceo_wording("the ceoship")  # no word boundary


BODY_HENDERSON = (
    "Inter Miami said Chief Soccer Officer and Sporting Director Chris Henderson will lead "
    "the club's preseason."
)
HENDERSON = [
    {"name": "Chris Henderson", "type": P},
    {"name": "Inter Miami", "type": ORG},
]
HENDERSON_REL = rel(
    "Chris Henderson", "CEO_OF", "Inter Miami", "Chief Soccer Officer and Sporting Director"
)


def test_henderson_ceo_of_is_demoted_in_v3_and_kept_in_v2(tmp_path) -> None:
    v2 = extract(tmp_path, BODY_HENDERSON, HENDERSON, [HENDERSON_REL], "v2")
    assert [r.type for r in v2.relations] == ["CEO_OF"]
    v3 = extract(tmp_path, BODY_HENDERSON, HENDERSON, [HENDERSON_REL], "v3")
    assert [r.type for r in v3.relations] == ["WORKS_AT"]
    assert v3.rule_hits["ceo_demoted_to_works_at"] == 1


def test_ceo_of_with_ceo_wording_stays(tmp_path) -> None:
    body = "Acme CEO Ann Lee spoke on Monday."
    ents = [{"name": "Ann Lee", "type": P}, {"name": "Acme", "type": ORG}]
    r = rel("Ann Lee", "CEO_OF", "Acme", "Acme CEO Ann Lee spoke")
    out = extract(tmp_path, body, ents, [r], "v3")
    assert [x.type for x in out.relations] == ["CEO_OF"]


def test_ceo_of_organization_to_person_is_swapped(tmp_path) -> None:
    body = "Acme CEO Ann Lee spoke on Monday."
    ents = [{"name": "Ann Lee", "type": P}, {"name": "Acme", "type": ORG}]
    r = rel("Acme", "CEO_OF", "Ann Lee", "Acme CEO Ann Lee spoke")
    v2 = extract(tmp_path, body, ents, [r], "v2")
    assert (v2.relations[0].from_name, v2.relations[0].to_name) == ("Acme", "Ann Lee")
    v3 = extract(tmp_path, body, ents, [r], "v3")
    x = v3.relations[0]
    assert (x.from_name, x.from_type, x.to_name, x.to_type) == ("Ann Lee", P, "Acme", ORG)
    assert x.from_id.startswith("person:") and x.to_id.startswith("organization:")


def test_ceo_of_with_unknown_endpoint_type_is_not_swapped(tmp_path) -> None:
    body = "Acme CEO Ann Lee spoke on Monday."
    ents = [{"name": "Ann Lee", "type": "Other"}, {"name": "Acme", "type": ORG}]
    r = rel("Acme", "CEO_OF", "Ann Lee", "Acme CEO Ann Lee spoke")
    out = extract(tmp_path, body, ents, [r], "v3")
    assert out.relations[0].from_name == "Acme"


# --- (2) former roles --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "quote",
    [
        "Jeff Luhnow, former McKinsey & Company management consultant, as General Manager",
        "Jeff Luhnow, formerly of McKinsey & Company",
        "Jeff Luhnow, who previously worked at McKinsey & Company",
        "Jeff Luhnow, ex-McKinsey consultant",
        "Jeff Luhnow used to work at McKinsey & Company",
    ],
)
def test_former_role_is_not_emitted(tmp_path, quote) -> None:
    body = f"The Astros hired {quote}."
    ents = [{"name": "Jeff Luhnow", "type": P}, {"name": "McKinsey & Company", "type": ORG}]
    r = rel("Jeff Luhnow", "WORKS_AT", "McKinsey & Company", quote)
    v2 = extract(tmp_path, body, ents, [r], "v2")
    assert len(v2.relations) == 1
    v3 = extract(tmp_path, body, ents, [r], "v3")
    assert v3.relations == []
    assert v3.rule_hits["former_role_dropped"] == 1


def test_former_for_another_entity_does_not_drop_a_current_role() -> None:
    quote = "Jeff Luhnow, former McKinsey consultant, is general manager of the Astros"
    assert not marks_former_role(quote, "Jeff Luhnow", "Astros")  # a comma ends the phrase
    # the marker binds to McKinsey (right after it), not to the Astros 50+ characters later
    assert marks_former_role(quote, "Jeff Luhnow", "McKinsey & Company")
    long_quote = (
        "Jeff Luhnow, " + "x" * 5 + " former chairman, " + "y" * 90 + " now leads the Astros"
    )
    assert not marks_former_role(long_quote, "Jeff Luhnow", "Astros")


def test_former_role_elsewhere_does_not_drop_the_new_role() -> None:
    quote = (
        "Former Wikimedia Foundation CEO Katherine Maher has been appointed as the new CEO of "
        "Web Summit"
    )
    assert not marks_former_role(quote, "Katherine Maher", "Web Summit")
    assert marks_former_role(quote, "Katherine Maher", "Wikimedia Foundation")


def test_former_role_matches_the_whole_object_name_first() -> None:
    quote = (
        "Dayo Abinusawa, founder of London's Awa Business School and a former lecturer at "
        "Cambridge University's Judge Business School"
    )
    assert not marks_former_role(quote, "Dayo Abinusawa", "Awa Business School")
    assert marks_former_role(quote, "Dayo Abinusawa", "Judge Business School")


def test_former_marker_before_subject() -> None:
    assert marks_former_role("former Apple CEO Tim Cook said", "Tim Cook", "Apple")
    assert marks_former_role(
        "Tim Cook said former Chief Executive Steve Ballmer", "Steve Ballmer", "Microsoft"
    )
    assert not marks_former_role("Tim Cook is the CEO of Apple", "Tim Cook", "Apple")


def test_former_marker_ignored_for_other_types(tmp_path) -> None:
    body = "The former club Acme acquired Beta last year."
    ents = [{"name": "Acme", "type": ORG}, {"name": "Beta", "type": ORG}]
    r = rel("Acme", "ACQUIRED", "Beta", "The former club Acme acquired Beta")
    out = extract(tmp_path, body, ents, [r], "v3")
    assert [x.type for x in out.relations] == ["ACQUIRED"]


# --- (2) dates ---------------------------------------------------------------------------------
def test_mojang_does_not_pass_the_jan_check(tmp_path) -> None:
    body = "Microsoft bought Minecraft developer Mojang for $2.5bn in 2014."
    ents = [{"name": "Microsoft", "type": ORG}, {"name": "Mojang", "type": ORG}]
    r = rel(
        "Microsoft",
        "ACQUIRED",
        "Mojang",
        "Microsoft bought Minecraft developer Mojang for $2.5bn in 2014",
        "2014-01-01",
    )
    v2 = extract(tmp_path, body, ents, [r], "v2")
    assert v2.relations[0].event_date == "2014-01-01"  # the old bug, kept in v2
    assert v2.relations[0].date_from_text is True
    v3 = extract(tmp_path, body, ents, [r], "v3")
    x = v3.relations[0]
    assert x.event_date == "2023-10-22" and x.date_from_text is False
    assert x.date_source == "article"
    assert v3.drops["bad_date"] == 1


def test_january_word_keeps_a_first_of_january_only_with_a_day() -> None:
    assert decide_date("2024-01-01", "It opened on January 1 this year").source == "text"
    assert decide_date("2024-01-01", "It opened on 1 Jan 2024").date == "2024-01-01"
    assert decide_date("2024-01-01", "It opened in January 2024").source == "article_month_only"
    assert decide_date("2014-01-01", "Mojang for $2.5bn in 2014").source == "article"


def test_month_only_mention_is_not_the_first_of_the_month(tmp_path) -> None:
    quote = (
        "The Associated Press announced in August that it had entered a licensing agreement "
        "with OpenAI"
    )
    body = quote + "."
    ents = [{"name": "Associated Press", "type": ORG}, {"name": "OpenAI", "type": ORG}]
    r = rel(
        "Associated Press",
        "PARTNERED_WITH",
        "OpenAI",
        quote,
        "2023-08-01",
    )
    v2 = extract(tmp_path, body, ents, [r], "v2")
    assert v2.relations[0].event_date == "2023-08-01"
    v3 = extract(tmp_path, body, ents, [r], "v3")
    assert v3.relations[0].event_date == "2023-10-22"
    assert v3.relations[0].date_source == "article_month_only"
    assert v3.rule_hits["date_month_only_to_article_date"] == 1


def test_stated_day_is_kept() -> None:
    d = decide_date("2023-08-15", "announced on 15 August")
    assert (d.date, d.source) == ("2023-08-15", "text")
    d = decide_date("2023-08-01", "announced on 1 August")
    assert (d.date, d.source) == ("2023-08-01", "text")
    d = decide_date("2023-08-01", "announced on August 1st")
    assert d.date == "2023-08-01"
    d = decide_date("2023-08-01", "signed 2023-08-01 in Paris")
    assert d.date == "2023-08-01"


def test_no_date_stays_article_date(tmp_path) -> None:
    body = "Acme CEO Ann Lee spoke on Monday."
    ents = [{"name": "Ann Lee", "type": P}, {"name": "Acme", "type": ORG}]
    out = extract(
        tmp_path, body, ents, [rel("Ann Lee", "CEO_OF", "Acme", "Acme CEO Ann Lee spoke")], "v3"
    )
    assert out.relations[0].event_date == "2023-10-22"
    assert out.relations[0].date_source == "article"


# --- (2) supersede guard -----------------------------------------------------------------------
def _ex(tmp_path, body, ents, relations):
    return extract(tmp_path, body, ents, relations, "v3")


def test_publication_dated_fact_does_not_supersede_a_text_dated_one(tmp_path) -> None:
    ents = [
        {"name": "Ann Lee", "type": P},
        {"name": "Acme", "type": ORG},
        {"name": "Beta", "type": ORG},
    ]
    body = "Ann Lee has worked at Acme since 2019-03-04, and Ann Lee visited Beta."
    a = _ex(
        tmp_path,
        body,
        ents,
        [
            rel(
                "Ann Lee",
                "WORKS_AT",
                "Acme",
                "Ann Lee has worked at Acme since 2019-03-04",
                "2019-03-04",
            ),
            rel("Ann Lee", "WORKS_AT", "Beta", "Ann Lee visited Beta"),
        ],
    )
    assert [(r.to_name, r.date_from_text) for r in a.relations] == [("Acme", True)]
    assert a.rule_hits["supersede_guard_dropped"] == 1


def test_guard_works_across_articles_and_keeps_unrelated(tmp_path) -> None:
    ents = [
        {"name": "Ann Lee", "type": P},
        {"name": "Acme", "type": ORG},
        {"name": "Beta", "type": ORG},
    ]
    body = "Ann Lee has worked at Acme since 2019-03-04. Ann Lee visited Beta. Acme acquired Beta."
    txt = _ex(
        tmp_path,
        body,
        ents,
        [
            rel(
                "Ann Lee",
                "WORKS_AT",
                "Acme",
                "Ann Lee has worked at Acme since 2019-03-04",
                "2019-03-04",
            )
        ],
    )
    pub = _ex(
        tmp_path,
        body,
        ents,
        [
            rel("Ann Lee", "WORKS_AT", "Beta", "Ann Lee visited Beta"),
            rel("Acme", "ACQUIRED", "Beta", "Acme acquired Beta"),
        ],
    )
    assert len(pub.relations) == 2  # alone, nothing to guard against
    assert guard_single_valued([txt, pub]) == 1
    assert [r.type for r in pub.relations] == ["ACQUIRED"]
    assert len(txt.relations) == 1


# --- (3) ANNOUNCED and RELATED_TO ----------------------------------------------------------------
def test_announced_person_object_is_dropped(tmp_path) -> None:
    body = "Fulham will host the Red Devils in the hopes of winning."
    ents = [{"name": "Fulham", "type": ORG}, {"name": "Manchester United", "type": ORG}]
    r = rel("Fulham", "ANNOUNCED", "Manchester United", "Fulham will host the Red Devils")
    v2 = extract(tmp_path, body, ents, [r], "v2")
    assert len(v2.relations) == 1
    v3 = extract(tmp_path, body, ents, [r], "v3")
    assert v3.relations == [] and v3.rule_hits["announced_dropped"] == 1


def test_announced_touchdown_is_dropped_not_retyped(tmp_path) -> None:
    body = (
        "Geno Smith rolls out and finds DK Metcalf, who hauls in his second touchdown for the "
        "Seahawks."
    )
    ents = [{"name": "DK Metcalf", "type": P}, {"name": "Seahawks", "type": ORG}]
    r = rel(
        "DK Metcalf", "ANNOUNCED", "Seahawks", "finds DK Metcalf, who hauls in his second touchdown"
    )
    out = extract(tmp_path, body, ents, [r], "v3")
    assert out.relations == []


def test_announced_person_org_retyped_when_the_quote_says_plays_for(tmp_path) -> None:
    body = "DK Metcalf plays for the Seahawks."
    ents = [{"name": "DK Metcalf", "type": P}, {"name": "Seahawks", "type": ORG}]
    r = rel("DK Metcalf", "ANNOUNCED", "Seahawks", "DK Metcalf plays for the Seahawks")
    out = extract(tmp_path, body, ents, [r], "v3")
    assert [(x.from_name, x.type, x.to_name) for x in out.relations] == [
        ("DK Metcalf", "WORKS_AT", "Seahawks")
    ]
    assert out.rule_hits["announced_retyped_works_at"] == 1


@pytest.mark.parametrize("quote", ["Metcalf joins the Seahawks", "Metcalf signs with the Seahawks"])
def test_announced_retyped_for_joins_and_signs_with(tmp_path, quote) -> None:
    ents = [{"name": "Metcalf", "type": P}, {"name": "Seahawks", "type": ORG}]
    out = extract(
        tmp_path, quote + ".", ents, [rel("Metcalf", "ANNOUNCED", "Seahawks", quote)], "v3"
    )
    assert [x.type for x in out.relations] == ["WORKS_AT"]


def test_announced_with_product_object_is_kept(tmp_path) -> None:
    body = "Apple announced the iPhone 15."
    ents = [{"name": "Apple", "type": ORG}, {"name": "iPhone 15", "type": "Product"}]
    out = extract(
        tmp_path,
        body,
        ents,
        [rel("Apple", "ANNOUNCED", "iPhone 15", "Apple announced the iPhone 15")],
        "v3",
    )
    assert [x.type for x in out.relations] == ["ANNOUNCED"]


def test_retyped_announced_former_is_dropped(tmp_path) -> None:
    body = "Smith, who joined the Jets, is a former Seahawks player."
    ents = [{"name": "Smith", "type": P}, {"name": "Seahawks", "type": ORG}]
    r = rel(
        "Smith", "ANNOUNCED", "Seahawks", "Smith, who joined the Jets, is a former Seahawks player"
    )
    assert extract(tmp_path, body, ents, [r], "v3").relations == []


def test_related_to_dropped_when_pair_has_specific_relation(tmp_path) -> None:
    body = "Ann Lee is the CEO of Acme. Ann Lee also appears with Acme."
    ents = [
        {"name": "Ann Lee", "type": P},
        {"name": "Acme", "type": ORG},
        {"name": "Beta", "type": ORG},
    ]
    rels = [
        rel("Acme", "RELATED_TO", "Ann Lee", "Ann Lee also appears with Acme"),
        rel("Ann Lee", "CEO_OF", "Acme", "Ann Lee is the CEO of Acme"),
        rel("Ann Lee", "RELATED_TO", "Beta", "Ann Lee is the CEO of Acme"),
    ]
    v2 = extract(tmp_path, body, ents, rels, "v2")
    assert len(v2.relations) == 3
    v3 = extract(tmp_path, body, ents, rels, "v3")
    assert sorted((r.type, r.to_name) for r in v3.relations) == [
        ("CEO_OF", "Acme"),
        ("RELATED_TO", "Beta"),
    ]
    assert v3.rule_hits["related_to_dropped"] == 1


def test_related_to_kept_when_the_specific_relation_is_for_another_pair(tmp_path) -> None:
    body = "Ann Lee is the CEO of Acme. Ann Lee met Beta."
    ents = [
        {"name": "Ann Lee", "type": P},
        {"name": "Acme", "type": ORG},
        {"name": "Beta", "type": ORG},
    ]
    rels = [
        rel("Ann Lee", "CEO_OF", "Acme", "Ann Lee is the CEO of Acme"),
        rel("Ann Lee", "RELATED_TO", "Beta", "Ann Lee met Beta"),
    ]
    assert len(extract(tmp_path, body, ents, rels, "v3").relations) == 2


# --- v2 is untouched ----------------------------------------------------------------------------
def test_v2_default_matches_explicit_v2(tmp_path) -> None:
    ents = HENDERSON
    a = extract(tmp_path, BODY_HENDERSON, ents, [HENDERSON_REL], "v2")
    assert a.rules_version == "v2" and a.rule_hits == {}
    assert a.relations[0].date_source == ""
    assert json.loads(json.dumps(a.to_dict()))["relations"][0]["type"] == "CEO_OF"


def test_default_analyse_is_v2(tmp_path) -> None:
    item = {"article_index": 1, "entities": HENDERSON, "relations": [HENDERSON_REL]}
    client, _, _ = make_client(tmp_path, FakeProvider(responder=lambda c: reply(item)))
    art = make_article(1, body=BODY_HENDERSON)
    out = analyse_articles([art], client=client, pack=1, candidates=fake_candidates)
    assert [r.type for r in out[0].relations] == ["CEO_OF"]
    assert isinstance(out[0], ArticleExtraction)
