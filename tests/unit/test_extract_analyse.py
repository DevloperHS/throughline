from __future__ import annotations

import json
import math

import pytest
from test_extract_support import (
    PUBLISHED,
    fake_candidates,
    good_item,
    good_reply,
    make_article,
    reply,
)
from test_llm_support import make_client

from throughline.ingest import analyse
from throughline.ingest.analyse import (
    MAX_ARTICLE_CHARS,
    analyse_articles,
    pack_groups,
    parse_iso_date,
    stock_calls_estimate,
    truncate_text,
)
from throughline.llm.providers.fake import FakeProvider
from throughline.llm.types import RawResult

BAD_JSON = "this is not json"


def run(tmp_path, provider, articles, **kw):
    client, ledger, _ = make_client(tmp_path, provider)
    kw.setdefault("candidates", fake_candidates)
    out = analyse_articles(articles, client=client, **kw)
    return out, client, ledger


# --- packing and truncation -------------------------------------------------------------------
def test_pack_respects_pack_size(tmp_path) -> None:
    provider = FakeProvider(responder=lambda call: good_reply(call.prompt.count("=== ARTICLE ")))
    arts = [make_article(i) for i in range(7)]
    out, _, _ = run(tmp_path, provider, arts, pack=3)
    assert len(provider.calls) == 3  # 3 + 3 + 1
    assert [a.packed_with for a in out] == [3, 3, 3, 3, 3, 3, 1]
    assert [a.url for a in out] == [a.url for a in arts]


def test_pack_one_is_one_call_per_article(tmp_path) -> None:
    provider = FakeProvider(responder=lambda call: good_reply(1))
    out, _, _ = run(tmp_path, provider, [make_article(i) for i in range(4)], pack=1)
    assert len(provider.calls) == 4
    assert all(not a.failed for a in out)


def test_pack_respects_char_cap() -> None:
    from throughline.ingest.analyse import _Prep

    preps = [_Prep(make_article(i), "x" * 14_000, False, [], i) for i in range(5)]
    groups = pack_groups(preps, pack=3, max_chars=36_000)
    assert [len(g) for g in groups] == [2, 2, 1]  # 3 x 14,000 would exceed 36,000
    assert all(sum(len(p.text) for p in g) <= 36_000 for g in groups)


def test_truncation_cuts_at_a_sentence_boundary() -> None:
    text = ("This is a sentence about Acme. " * 1000).strip()
    cut, was = truncate_text(text, 1000)
    assert was and len(cut) <= 1000 and cut.endswith("Acme.")
    short, was2 = truncate_text("Short text.", 1000)
    assert short == "Short text." and not was2


def test_truncated_flag_and_budget_reach_the_result(tmp_path) -> None:
    body = "Acme Corp acquired Beta Inc. " + ("Filler sentence here. " * 2000)
    provider = FakeProvider(responder=lambda call: good_reply(1))
    out, _, _ = run(tmp_path, provider, [make_article(1, body=body)], pack=1)
    assert out[0].truncated
    prompt = provider.calls[0].prompt
    assert len(prompt) < MAX_ARTICLE_CHARS + 6000


def test_call_parameters(tmp_path) -> None:
    provider = FakeProvider(responder=lambda call: good_reply(2))
    run(tmp_path, provider, [make_article(1), make_article(2)])
    call = provider.calls[0]
    assert call.temperature == 0.0 and call.max_tokens >= 4000
    assert call.json_schema["properties"]["articles"]["minItems"] == 2


# --- validation ------------------------------------------------------------------------------
def test_good_reply_is_kept_with_dates_and_ids(tmp_path) -> None:
    provider = FakeProvider([good_reply(1)])
    out, _, _ = run(tmp_path, provider, [make_article(1)], pack=1)
    a = out[0]
    assert not a.failed and len(a.relations) == 2
    acq = next(r for r in a.relations if r.type == "ACQUIRED")
    assert acq.event_date == "2023-09-01" and acq.quote_verified
    assert (acq.from_id, acq.to_id) == ("organization:acme", "organization:beta")
    ceo = next(r for r in a.relations if r.type == "CEO_OF")
    assert ceo.event_date == "2023-10-07"  # no relation date: published date
    assert {e.id for e in a.entities} == {
        "organization:acme",
        "organization:beta",
        "person:ann-lee",
    }
    assert sum(a.drops.values()) == 0


def test_validation_drops_each_kind(tmp_path) -> None:
    rels = [
        {
            "from": "Acme Corp",
            "type": "ACQUIRED",
            "to": "Beta Inc",
            "date": "1999-01-01",
            "quote": "Acme Corp acquired Beta Inc",
        },  # bad date, kept
        {
            "from": "Acme Corp",
            "type": "LOVES",
            "to": "Beta Inc",
            "date": "",
            "quote": "Acme Corp acquired Beta Inc",
        },  # bad type
        {
            "from": "Acme Corp",
            "type": "SUED",
            "to": "Nobody Ltd",
            "date": "",
            "quote": "Acme Corp acquired Beta Inc",
        },  # junk endpoint
        {
            "from": "It",
            "type": "SUED",
            "to": "Beta Inc",
            "date": "",
            "quote": "Acme Corp acquired Beta Inc",
        },  # pronoun
        {
            "from": "Acme Corp",
            "type": "SUED",
            "to": "Beta Inc",
            "date": "",
            "quote": "Acme Corp sued Beta Inc in court",
        },  # quote not in text
        {"from": "Acme Corp", "type": "SUED", "to": "Beta Inc", "date": "", "quote": ""},
        {
            "from": "Acme Corp",
            "type": "SUED",
            "to": "Acme Corp",
            "date": "",
            "quote": "Acme Corp acquired Beta Inc",
        },  # self loop
        {
            "from": "Acme Corp",
            "type": "bought",
            "to": "Beta Inc",
            "date": "2031-02-03",
            "quote": "acme corp   acquired beta inc",
        },  # synonym -> ACQUIRED, duplicate, bad date
    ]
    provider = FakeProvider([reply(good_item(1, relations=rels))])
    out, _, _ = run(tmp_path, provider, [make_article(1)], pack=1)
    a = out[0]
    assert [r.type for r in a.relations] == ["ACQUIRED"]
    assert a.relations[0].event_date == "2023-10-07"  # 1999 ignored, published date used
    d = a.drops
    assert d["bad_type"] == 1 and d["junk_endpoint"] == 1 and d["pronoun_endpoint"] == 1
    assert d["quote_unverified"] == 1 and d["no_quote"] == 1 and d["self_loop"] == 1
    assert d["type_mapped"] == 1 and d["duplicate_relation"] == 1 and d["bad_date"] == 2
    assert a.raw_relations == 8


def test_endpoint_from_candidates_is_accepted(tmp_path) -> None:
    item = good_item(1, entities=[{"name": "Beta Inc", "type": "Organization"}])
    provider = FakeProvider([reply(item)])
    out, _, _ = run(tmp_path, provider, [make_article(1)], pack=1)
    assert "organization:acme" in {e.id for e in out[0].entities}  # added from the candidate
    assert any(r.type == "ACQUIRED" for r in out[0].relations)


def test_quote_matching_ignores_whitespace_and_quote_marks(tmp_path) -> None:
    body = "Ann said “we  will\nlaunch Orbit” in Paris. Acme Corp acquired Beta Inc."
    rel = {
        "from": "Acme Corp",
        "type": "ANNOUNCED",
        "to": "Beta Inc",
        "date": "",
        "quote": 'Ann said "we will launch Orbit" in Paris.',
    }
    provider = FakeProvider([reply(good_item(1, relations=[rel]))])
    out, _, _ = run(tmp_path, provider, [make_article(1, body=body)], pack=1)
    assert len(out[0].relations) == 1


def test_relation_cap(tmp_path) -> None:
    rels = [
        {
            "from": "Acme Corp",
            "type": "ACQUIRED",
            "to": f"Target {i}",
            "date": "",
            "quote": "Acme Corp acquired Beta Inc",
        }
        for i in range(40)
    ]
    ents = [{"name": f"Target {i}", "type": "Organization"} for i in range(40)]
    ents.append({"name": "Acme Corp", "type": "Organization"})
    provider = FakeProvider([reply(good_item(1, entities=ents, relations=rels))])
    out, _, _ = run(tmp_path, provider, [make_article(1)], pack=1)
    assert len(out[0].relations) == 25 and out[0].drops["over_cap"] == 15


def test_year_only_date_padded_to_january_first_is_ignored(tmp_path) -> None:
    rels = [
        {
            "from": "Acme Corp",
            "type": "ACQUIRED",
            "to": "Beta Inc",
            "date": "2011-01-01",
            "quote": "Acme Corp acquired Beta Inc",
        },
    ]
    provider = FakeProvider([reply(good_item(1, relations=rels))])
    out, _, _ = run(tmp_path, provider, [make_article(1)], pack=1)
    assert out[0].relations[0].event_date == "2023-10-07" and out[0].drops["bad_date"] == 1


def test_parse_iso_date() -> None:
    assert parse_iso_date("2023-10-04") == ("2023-10-04", False)
    assert parse_iso_date("2023-10-04T10:00:00Z") == ("2023-10-04", False)
    assert parse_iso_date("") == (None, False) and parse_iso_date(None) == (None, False)
    assert parse_iso_date("1999-12-31") == (None, True)
    assert parse_iso_date("2031-01-01") == (None, True)
    assert parse_iso_date("2023-02-30") == (None, True)
    assert parse_iso_date("last Tuesday") == (None, True)


# --- failure handling -----------------------------------------------------------------------
def test_wrong_article_count_splits_into_single_calls(tmp_path) -> None:
    # packed reply has 2 items for 3 articles; then three single replies
    provider = FakeProvider([good_reply(2), good_reply(1), good_reply(1), good_reply(1)])
    out, _, _ = run(tmp_path, provider, [make_article(i) for i in range(3)], pack=3)
    assert len(provider.calls) == 4
    assert all(not a.failed and len(a.relations) == 2 for a in out)
    assert all(a.packed_with == 1 for a in out)
    assert sum(a.calls for a in out) == pytest.approx(4)  # the packed attempt is still counted


def test_invalid_json_after_repair_splits_then_one_article_fails(tmp_path) -> None:
    # packed: bad, bad (client repair). singles: ok, bad+bad (fails), ok
    provider = FakeProvider(
        [BAD_JSON, BAD_JSON, good_reply(1), BAD_JSON, BAD_JSON, good_reply(1)],
    )
    out, _, _ = run(tmp_path, provider, [make_article(i) for i in range(3)], pack=3)
    assert [a.failed for a in out] == [False, True, False]
    assert out[1].reason == "llm_error" and out[1].relations == []
    assert len(provider.calls) == 6


def test_provider_error_never_raises(tmp_path) -> None:
    from throughline.llm.types import LLMError

    provider = FakeProvider(responder=lambda call: LLMError("boom"))
    out, _, _ = run(tmp_path, provider, [make_article(1), make_article(2)], pack=2)
    assert all(a.failed and a.reason == "llm_error" for a in out)


def test_repair_retry_is_a_counted_call(tmp_path) -> None:
    provider = FakeProvider([BAD_JSON, good_reply(1)])
    out, _, _ = run(tmp_path, provider, [make_article(1)], pack=1)
    assert out[0].calls == 2 and not out[0].failed


# --- cost accounting ------------------------------------------------------------------------
def test_cost_shares_sum_to_the_call_totals(tmp_path) -> None:
    arts = [
        make_article(1, body="A" * 10 + ". Acme Corp acquired Beta Inc. " + "x " * 400),
        make_article(2),
        make_article(3),
    ]
    raw = RawResult(good_reply(3), tokens_in=900, tokens_out=300)
    provider = FakeProvider([raw], delay=0.0)
    out, client, ledger = run(tmp_path, provider, arts, pack=3)
    assert sum(a.calls for a in out) == pytest.approx(1)
    assert sum(a.tokens_in for a in out) == pytest.approx(900)
    assert sum(a.tokens_out for a in out) == pytest.approx(300)
    ok = [e for e in ledger.entries() if e.status == "ok"]
    assert sum(a.seconds for a in out) == pytest.approx(sum(e.seconds for e in ok))
    # the long article carries the largest share
    assert out[0].tokens_in > out[1].tokens_in == pytest.approx(out[2].tokens_in)


def test_stock_estimate_maths() -> None:
    assert stock_calls_estimate("x" * 2048) == 4  # 512 tokens = 1 chunk
    assert stock_calls_estimate("x" * 2049) == 8
    assert stock_calls_estimate("x" * 10_000) == math.ceil(2500 / 512) * 4 == 20
    assert stock_calls_estimate("") == 0


def test_stock_estimate_uses_the_full_untruncated_text(tmp_path) -> None:
    body = "Acme Corp acquired Beta Inc. " + ("Filler sentence here. " * 2000)
    provider = FakeProvider([good_reply(1)])
    out, _, _ = run(tmp_path, provider, [make_article(1, body=body)], pack=1)
    assert out[0].stock_calls_estimate == stock_calls_estimate(body) > 4 * 6


def test_second_run_is_all_cache_hits_with_zero_provider_calls(tmp_path) -> None:
    arts = [make_article(i) for i in range(4)]
    provider = FakeProvider(responder=lambda call: good_reply(call.prompt.count("=== ARTICLE ")))
    client, _, _ = make_client(tmp_path, provider)
    first = analyse_articles(arts, client=client, pack=3, candidates=fake_candidates)
    n = len(provider.calls)
    second = analyse_articles(arts, client=client, pack=3, candidates=fake_candidates)
    assert len(provider.calls) == n == 2
    assert all(a.cache_hit and a.calls == 0 for a in second)
    assert not any(a.cache_hit for a in first)
    assert [a.relations for a in first] == [a.relations for a in second]


def test_prompt_edit_invalidates_the_cache(tmp_path, monkeypatch) -> None:
    provider = FakeProvider(responder=lambda call: good_reply(1))
    client, _, _ = make_client(tmp_path, provider)
    arts = [make_article(1)]
    analyse_articles(arts, client=client, pack=1, candidates=fake_candidates)
    alt = tmp_path / "extract.v2.txt"
    alt.write_text(analyse.PROMPT_PATH.read_text(encoding="utf-8") + "\nExtra.\n")
    monkeypatch.setattr(analyse, "PROMPT_PATH", alt)
    analyse_articles(arts, client=client, pack=1, candidates=fake_candidates)
    assert len(provider.calls) == 2


def test_builtin_purpose_writes_committed_cache_and_user_purpose_local(tmp_path) -> None:
    provider = FakeProvider(responder=lambda call: good_reply(1))
    client, ledger, _ = make_client(tmp_path, provider)
    analyse_articles(
        [make_article(1)],
        client=client,
        pack=1,
        candidates=fake_candidates,
        purpose="builtin_extract",
    )
    assert list((tmp_path / "cache" / "eval").glob("*.json"))
    assert not (tmp_path / ".cache" / "llm").exists()
    analyse_articles([make_article(2)], client=client, pack=1, candidates=fake_candidates)
    assert list((tmp_path / ".cache" / "llm").glob("*.json"))
    assert {e.purpose for e in ledger.entries()} == {"builtin_extract", "user_extract"}


def test_result_is_json_serialisable(tmp_path) -> None:
    provider = FakeProvider([good_reply(1)])
    out, _, _ = run(tmp_path, provider, [make_article(1)], pack=1)
    assert json.loads(json.dumps(out[0].to_dict()))["url"] == out[0].url


def test_published_constant_used() -> None:
    assert PUBLISHED.year == 2023
