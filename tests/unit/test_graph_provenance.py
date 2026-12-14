"""Provenance fallbacks without a graph: quote and endpoint matching, ambiguity."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("selfgraph")

from throughline.graph.provenance import (  # noqa: E402
    normalise,
    relation_endpoints,
    source_for_relation,
)


def rec(text="Acme Corp -[ACQUIRED]-> Beta Inc", source_id=None, source_ids=()):
    return SimpleNamespace(
        kind="relation", text=text, source_id=source_id, source_ids=list(source_ids)
    )


def art(body, published="2023-10-07"):
    return SimpleNamespace(body=body, published_at=published)


def test_relation_endpoints_and_normalise():
    assert relation_endpoints("Acme Corp -[ACQUIRED]-> Beta Inc") == ("Acme Corp", "Beta Inc")
    assert relation_endpoints("A -[X]-> B [conflict]") == ("A", "B")
    assert relation_endpoints("Beta Inc [Organization]") is None
    assert normalise("Acme’s  “deal”\n") == 'acme\'s "deal"'


def test_own_source_ids_win():
    m = source_for_relation(rec(source_ids=["u1"]), {"u1": art("x")})
    assert (m.url, m.how) == ("u1", "source_ids")


def test_unknown_url_without_metadata_still_returned():
    m = source_for_relation(rec(source_id="u9"), {"u1": art("x")})
    assert m.url == "u9" and m.article is None


def test_quote_in_passage_beats_body_search():
    passages = [SimpleNamespace(kind="passage", source_id="u2", text="Acme Corp bought Beta Inc.")]
    articles = {"u1": art("Acme Corp bought Beta Inc."), "u2": art("other")}
    m = source_for_relation(rec(), articles, quote="acme corp  bought beta inc", passages=passages)
    assert (m.url, m.how) == ("u2", "quote_passage")


def test_syndicated_copies_are_flagged_ambiguous_and_earliest_wins():
    articles = {
        "late": art("Acme Corp bought Beta Inc.", "2023-10-09"),
        "early": art("Acme Corp bought Beta Inc.", "2023-10-07"),
    }
    m = source_for_relation(rec(), articles, quote="Acme Corp bought Beta Inc")
    assert m.url == "early" and m.ambiguous and m.candidates == ("early", "late")


def test_endpoint_fallback_needs_exactly_one_source():
    one = {"u1": art("Acme Corp bought Beta Inc."), "u2": art("Acme Corp sells shoes.")}
    assert source_for_relation(rec(), one).url == "u1"
    two = {"u1": art("Acme Corp bought Beta Inc."), "u2": art("Beta Inc was bought by Acme Corp.")}
    assert source_for_relation(rec(), two) is None


def test_nothing_matches_returns_none():
    assert source_for_relation(rec(), {"u1": art("unrelated")}, quote="not there") is None
    assert source_for_relation(rec(text="Beta Inc [Organization]"), {"u1": art("x")}) is None
