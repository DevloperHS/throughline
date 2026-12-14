"""Writer payload, guards and batch summary with a recording fake graph (no SelfGraph needed)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("selfgraph")

import throughline.graph.writer as writer  # noqa: E402
from throughline.graph.batching import make_entity_id  # noqa: E402
from throughline.graph.writer import (  # noqa: E402
    NamespaceMismatchError,
    WriteResult,
    build_facts,
    write_article,
    write_articles,
)
from throughline.ingest.analyse import (  # noqa: E402
    ArticleExtraction,
    ExtractedEntity,
    ExtractedRelation,
)
from throughline.ingest.corpus import Article  # noqa: E402
from throughline.workspaces import ReadOnlyWorkspaceError, Workspace  # noqa: E402

BUILTIN = Workspace(
    id="builtin_multihop",
    name="b",
    kind="builtin",
    read_only=True,
    namespace="builtin_multihop",
)
USER = Workspace(id="my", name="m", kind="user", read_only=False, namespace="user_my")

PUBLISHED = datetime(2023, 10, 7, 12, 30, tzinfo=UTC)


def article(url="https://news.test/a", body="Acme Corp acquired Beta Inc.", **kw) -> Article:
    base = dict(
        url=url,
        title="Acme buys Beta",
        body=body,
        outlet="The Wire",
        author=None,
        category="business",
        published_at=PUBLISHED,
    )
    base.update(kw)
    return Article(**base)


def relation(
    typ="ACQUIRED",
    frm=("Acme Corp", "Organization"),
    to=("Beta Inc", "Organization"),
    when="2023-10-05",
    quote="Acme Corp acquired Beta Inc.",
) -> ExtractedRelation:
    return ExtractedRelation(
        from_name=frm[0],
        from_type=frm[1],
        type=typ,
        to_name=to[0],
        to_type=to[1],
        event_date=when,
        quote=quote,
        quote_verified=True,
    )


def extraction(url="https://news.test/a", relations=None, **kw) -> ArticleExtraction:
    rels = [relation()] if relations is None else relations
    return ArticleExtraction(
        url=url,
        entities=[ExtractedEntity("Acme Corp", "Organization", "organization:acme")],
        relations=rels,
        **kw,
    )


class FakeInsert:
    def __init__(self, fail_urls=(), status="created"):
        self.calls: list[tuple[str, dict]] = []
        self.fail_urls = set(fail_urls)
        self.status = status

    def _result(self, facts):
        return SimpleNamespace(
            status=self.status,
            warnings=[SimpleNamespace(code="w1", message="careful")],
            entities=facts.get("entities", []),
            relations=facts.get("relations", []),
            outcomes=None,
        )

    async def text(self, text, **kw):
        if kw["source_id"] in self.fail_urls:
            raise RuntimeError("boom")
        self.calls.append(("text", {"text": text, **kw}))
        return self._result(kw["facts"])

    async def facts(self, facts, **kw):
        self.calls.append(("facts", {"facts": facts, **kw}))
        return self._result(facts)


class FakeGraph:
    def __init__(self, namespace="user_my", **kw):
        self.namespace = namespace
        self.insert = FakeInsert(**kw)


def run(coro):
    return asyncio.run(coro)


# --- payload ------------------------------------------------------------------------------------
def test_text_call_shape_and_relation_payload():
    g = FakeGraph()
    res = run(write_article(g, USER, article(), extraction()))
    ((kind, call),) = g.insert.calls
    assert kind == "text"
    assert call["text"] == "Acme Corp acquired Beta Inc."
    assert call["source_id"] == "https://news.test/a"
    assert call["event_time"] == PUBLISHED.isoformat()
    assert call["replace_source"] is True
    assert call["metadata"] == {
        "title": "Acme buys Beta",
        "outlet": "The Wire",
        "published_at": PUBLISHED.isoformat(),
        "category": "business",
    }  # author is None and left out
    (rel,) = call["facts"]["relations"]
    assert rel["from_entity"] == make_entity_id("Organization", "Acme Corp") == "organization:acme"
    assert rel["to_entity"] == "organization:beta"  # endpoint added, suffix dropped by entity_id
    assert rel["event_time"] == "2023-10-05"
    assert rel["evidence"] == [
        {"source_id": "https://news.test/a", "quote": "Acme Corp acquired Beta Inc."}
    ]
    ids = {e["id"] for e in call["facts"]["entities"]}
    assert ids == {"organization:acme", "organization:beta"}
    assert res.status == "created" and res.relations_written == 1 and res.entities_written == 2
    assert res.warnings == ["w1: careful"]
    assert res.chunks_written == 1 and res.extraction == "ok"


def test_relation_without_date_falls_back_to_article_date():
    facts = build_facts(article(), extraction(relations=[relation(when=None)]))
    assert facts["relations"][0]["event_time"] == PUBLISHED.isoformat()


def test_relation_without_any_date_has_no_event_time():
    facts = build_facts(article(published_at=None), extraction(relations=[relation(when=None)]))
    assert "event_time" not in facts["relations"][0]


@pytest.mark.parametrize(
    "ext, state",
    [
        (extraction(failed=True, reason="llm_error"), "failed"),
        (extraction(relations=[]), "empty"),
        (None, "empty"),
    ],
)
def test_failed_or_empty_extraction_still_stores_text_without_facts(ext, state):
    g = FakeGraph()
    res = run(write_article(g, USER, article(), ext))
    ((_, call),) = g.insert.calls
    assert call["text"] == "Acme Corp acquired Beta Inc."
    assert call["facts"] == {"entities": [], "relations": []}  # keeps the extractor out
    assert res.extraction == state and "passages only" in res.note
    assert res.relations_written == 0 and not res.facts_written


def test_over_cap_relations_use_split_facts(monkeypatch):
    monkeypatch.setattr(writer, "MAX_RELATIONS_PER_CALL", 2)
    rels = [relation(typ="RELATED_TO", to=(f"Co {i}", "Organization")) for i in range(5)]
    g = FakeGraph()
    res = run(write_article(g, USER, article(), extraction(relations=rels)))
    kinds = [k for k, _ in g.insert.calls]
    assert kinds[0] == "text" and set(kinds[1:]) == {"facts"}
    sent = [r for _, c in g.insert.calls for r in (c.get("facts") or {}).get("relations", [])]
    assert len(sent) == 5
    assert all(c.get("source_id") == "https://news.test/a" for _, c in g.insert.calls)
    # entities go out before any relation batch
    first_rel = next(i for i, (_, c) in enumerate(g.insert.calls) if c["facts"].get("relations"))
    assert any(c["facts"].get("entities") for _, c in g.insert.calls[:first_rel])
    assert res.relations_written == 5


def test_unchanged_writes_nothing_and_reports_zero():
    g = FakeGraph(status="unchanged")
    res = run(write_article(g, USER, article(), extraction()))
    assert res.unchanged and res.entities_written == 0 and res.relations_written == 0
    assert res.chunks_written is None


def test_empty_body_and_missing_url_raise():
    with pytest.raises(ValueError, match="empty body"):
        run(write_article(FakeGraph(), USER, article(body="  \n"), extraction()))
    with pytest.raises(ValueError, match="no URL"):
        run(write_article(FakeGraph(), USER, article(url=" "), extraction()))


# --- guards -------------------------------------------------------------------------------------
def test_read_only_workspace_rejected_without_flag():
    g = FakeGraph(namespace="builtin_multihop")
    with pytest.raises(ReadOnlyWorkspaceError):
        run(write_article(g, BUILTIN, article(), extraction()))
    assert g.insert.calls == []


def test_builtin_ingest_flag_allows_builtin_write():
    g = FakeGraph(namespace="builtin_multihop")
    res = run(write_article(g, BUILTIN, article(), extraction(), builtin_ingest=True))
    assert res.status == "created" and len(g.insert.calls) == 1


def test_builtin_flag_rejected_for_user_workspace():
    with pytest.raises(ValueError, match="built-in"):
        run(write_article(FakeGraph(), USER, article(), extraction(), builtin_ingest=True))


@pytest.mark.parametrize(
    "ns, ws, flag",
    [("builtin_multihop", USER, False), ("user_my", BUILTIN, True), ("user_other", USER, False)],
)
def test_namespace_mismatch_raises_and_writes_nothing(ns, ws, flag):
    g = FakeGraph(namespace=ns)
    with pytest.raises(NamespaceMismatchError):
        run(write_article(g, ws, article(), extraction(), builtin_ingest=flag))
    assert g.insert.calls == []


# --- batch --------------------------------------------------------------------------------------
def test_write_articles_continues_after_one_error_and_reports_progress():
    items = [
        (article(url=f"https://news.test/{i}"), extraction(url=f"https://news.test/{i}"))
        for i in range(4)
    ]
    g = FakeGraph(fail_urls={"https://news.test/1"})
    seen = []
    summary = run(
        write_articles(g, USER, items, progress=lambda done, total, r: seen.append((done, total)))
    )
    assert summary.total == 4 and summary.created == 3
    assert [e.url for e in summary.errors] == ["https://news.test/1"]
    assert "RuntimeError: boom" in summary.errors[0].error
    assert seen == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert all(isinstance(r, WriteResult) for r in summary.results)
    assert summary.relations_written == 3


def test_write_articles_guard_raises_before_any_write():
    g = FakeGraph(namespace="builtin_multihop")
    with pytest.raises(ReadOnlyWorkspaceError):
        run(write_articles(g, BUILTIN, [(article(), extraction())]))
    assert g.insert.calls == []


def test_write_articles_concurrency_validated_and_keeps_order():
    items = [(article(url=f"https://news.test/{i}"), None) for i in range(3)]
    with pytest.raises(ValueError):
        run(write_articles(FakeGraph(), USER, items, concurrency=0))
    summary = run(write_articles(FakeGraph(), USER, items, concurrency=3))
    assert [r.url for r in summary.results] == [a.url for a, _ in items]


def test_pair_extractions_matches_by_url():
    a1, a2 = article(url="u1"), article(url="u2")
    e2 = extraction(url="u2")
    assert writer.pair_extractions([a1, a2], [e2]) == [(a1, None), (a2, e2)]
