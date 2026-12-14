"""Graph writer on SelfGraph SQLiteStore: passages, event times, idempotency (no network)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

pytest.importorskip("selfgraph")

from throughline.graph import open_graph  # noqa: E402
from throughline.graph.provenance import source_for_relation  # noqa: E402
from throughline.graph.store import GraphConfig  # noqa: E402
from throughline.graph.writer import write_article, write_articles  # noqa: E402
from throughline.ingest.analyse import ArticleExtraction, ExtractedRelation  # noqa: E402
from throughline.ingest.corpus import Article  # noqa: E402
from throughline.workspaces import ReadOnlyWorkspaceError, Workspace  # noqa: E402

USER = Workspace(id="one", name="m", kind="user", read_only=False, namespace="user_one")
USER2 = Workspace(id="two", name="m", kind="user", read_only=False, namespace="user_two")
BUILTIN = Workspace(
    id="builtin_multihop", name="b", kind="builtin", read_only=True, namespace="builtin_multihop"
)

URL_A = "https://news.test/acme-beta"
BODY_A = (
    "Acme Corp acquired Beta Inc in a deal first reported in September. "
    "The purchase price was not disclosed."
)
QUOTE_A = "Acme Corp acquired Beta Inc"
URL_B = "https://news.test/acme-ceo"
BODY_B = "Bob Lee was named chief executive of Acme Corp on 2023-11-20."


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def cfg(tmp_path):
    return GraphConfig(sqlite_path=str(tmp_path / "graph.sqlite"))


def art(url, body, published="2023-10-07T00:00:00+00:00", **kw) -> Article:
    return Article(
        url=url,
        title=kw.pop("title", "Headline"),
        body=body,
        outlet="The Wire",
        author="Pat",
        category="business",
        published_at=datetime.fromisoformat(published) if published else None,
        **kw,
    )


def rel(typ, frm, to, when, quote) -> ExtractedRelation:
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


ACME = ("Acme Corp", "Organization")
BETA = ("Beta Inc", "Organization")
BOB = ("Bob Lee", "Person")


def ext_a(when="2023-09-10") -> ArticleExtraction:
    return ArticleExtraction(url=URL_A, relations=[rel("ACQUIRED", ACME, BETA, when, QUOTE_A)])


def ext_b() -> ArticleExtraction:
    return ArticleExtraction(
        url=URL_B,
        relations=[rel("CEO_OF", BOB, ACME, "2023-11-20", "Bob Lee was named chief executive")],
    )


def has(res, text):
    return text.lower() in str(res.context).lower()


def test_article_retrievable_as_passage_with_source_url(cfg):
    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            w = await write_article(g, USER, art(URL_A, BODY_A), ext_a())
            assert w.status == "created" and w.relations_written == 1 and w.chunks_written == 1
            res = await g.retrieve("who acquired Beta Inc", numbered=True)
            passage = next(e for e in res.evidence if e.kind == "passage")
            assert passage.source_id == URL_A and "purchase price" in passage.text
            relation = next(e for e in res.evidence if e.kind == "relation")
            assert relation.source_ids == [URL_A]
            assert has(res, "Acme Corp -[ACQUIRED]-> Beta Inc")
            # metadata is stored on the source version
            info = await g.sources.get(URL_A)
            assert info.versions[-1].metadata["title"] == "Headline"
            assert info.versions[-1].metadata["outlet"] == "The Wire"
            assert info.versions[-1].event_time.date().isoformat() == "2023-10-07"

    run(go())


def test_relation_event_time_respected_by_as_of(cfg):
    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            await write_article(g, USER, art(URL_A, BODY_A), ext_a(when="2023-09-10"))
            q = "who acquired Beta Inc"
            assert not has(await g.retrieve(q, as_of="2023-09-01"), "-[ACQUIRED]->")
            assert has(await g.retrieve(q, as_of="2023-09-11"), "-[ACQUIRED]->")

    run(go())


def test_relation_without_date_uses_article_date(cfg):
    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            await write_article(g, USER, art(URL_A, BODY_A), ext_a(when=None))
            q = "who acquired Beta Inc"
            assert not has(await g.retrieve(q, as_of="2023-10-01"), "-[ACQUIRED]->")
            assert has(await g.retrieve(q, as_of="2023-10-08"), "-[ACQUIRED]->")

    run(go())


def test_namespaces_isolated(cfg):
    async def go():
        async with open_graph(USER.namespace, config=cfg) as g1:
            await write_article(g1, USER, art(URL_A, BODY_A), ext_a())
        async with open_graph(USER2.namespace, config=cfg) as g2:
            res = await g2.retrieve("who acquired Beta Inc")
            assert res.reason == "empty_graph" and "acme" not in str(res.context).lower()
        async with open_graph(USER.namespace, config=cfg) as g1:
            assert has(await g1.retrieve("who acquired Beta Inc"), "-[ACQUIRED]->")

    run(go())


def test_builtin_guard_and_namespace_mismatch_on_real_graph(cfg):
    async def go():
        async with open_graph(BUILTIN.namespace, config=cfg) as g:
            with pytest.raises(ReadOnlyWorkspaceError):
                await write_article(g, BUILTIN, art(URL_A, BODY_A), ext_a())
            assert (await g.retrieve("acme")).reason == "empty_graph"
            ok = await write_article(g, BUILTIN, art(URL_A, BODY_A), ext_a(), builtin_ingest=True)
            assert ok.status == "created"
            # user data can never land in the built-in namespace
            with pytest.raises(ValueError, match="namespace"):
                await write_article(g, USER, art(URL_B, BODY_B), ext_b())
        async with open_graph(USER.namespace, config=cfg) as g:
            with pytest.raises(ValueError, match="namespace"):
                await write_article(g, BUILTIN, art(URL_B, BODY_B), ext_b(), builtin_ingest=True)
            assert (await g.retrieve("Bob Lee")).reason == "empty_graph"

    run(go())


def test_rewrite_same_article_is_a_noop(cfg):
    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            first = await write_article(g, USER, art(URL_A, BODY_A), ext_a())
            before = await g.sources.get(URL_A)
            again = await write_article(g, USER, art(URL_A, BODY_A), ext_a())
            assert first.status == "created"
            assert again.unchanged and again.status == "unchanged"
            assert again.entities_written == again.relations_written == 0
            after = await g.sources.get(URL_A)
            assert [v.id for v in after.versions] == [v.id for v in before.versions]
            assert after.relations == before.relations == 1

    run(go())


def test_changed_body_replaces_the_source(cfg):
    new_body = "Acme Corp dropped its offer for Beta Inc after regulators objected."

    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            await write_article(g, USER, art(URL_A, BODY_A), ext_a())
            changed = await write_article(g, USER, art(URL_A, new_body), None)
            assert changed.status == "updated"
            info = await g.sources.get(URL_A)
            assert len(info.versions) == 2 and info.source_version == info.versions[-1].id
            res = await g.retrieve("what happened with Beta Inc", numbered=True)
            texts = [e.text for e in res.evidence if e.kind == "passage"]
            assert texts == [new_body]  # the old passage is no longer quoted
            # the old relation only the old version stated is retired, but as_of still reads it
            assert not has(res, "-[ACQUIRED]->")
            old = await g.retrieve("who acquired Beta Inc", as_of="2023-09-15")
            assert has(old, "-[ACQUIRED]->")

    run(go())


@pytest.mark.parametrize("kind", ["failed", "empty"])
def test_failed_or_empty_extraction_still_gives_bm25_passages(cfg, kind):
    ext = (
        ArticleExtraction(url=URL_A, failed=True, reason="llm_error")
        if kind == "failed"
        else ArticleExtraction(url=URL_A)
    )

    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            w = await write_article(g, USER, art(URL_A, BODY_A), ext)
            assert w.status == "created" and w.relations_written == 0 and w.extraction == kind
            res = await g.retrieve("purchase price disclosed", numbered=True)
            passages = [e for e in res.evidence if e.kind == "passage"]
            assert passages and passages[0].source_id == URL_A
            assert not any(e.kind == "relation" for e in res.evidence)  # no junk relations
            assert (await g.relations.list()).items == []

    run(go())


def test_summary_continues_after_one_article_raises(cfg):
    items = [
        (art(URL_A, BODY_A), ext_a()),
        (art("https://news.test/blank", "   "), None),  # raises: empty body
        (art(URL_B, BODY_B), ext_b()),
    ]

    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            s = await write_articles(g, USER, items)
            assert s.created == 2 and len(s.errors) == 1 and "empty body" in s.errors[0].error
            # a rerun resumes: finished articles are no-ops, the bad one fails again
            s2 = await write_articles(g, USER, items)
            assert s2.unchanged == 2 and s2.created == 0 and len(s2.errors) == 1

    run(go())


def test_known_at_reproducible_after_a_second_article(cfg):
    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            await write_article(g, USER, art(URL_A, BODY_A), ext_a())
            await asyncio.sleep(0.05)
            stamp = datetime.now(UTC).isoformat()
            await asyncio.sleep(0.05)
            await write_article(g, USER, art(URL_B, BODY_B, "2023-11-21T00:00:00+00:00"), ext_b())
            q = "who is CEO of Acme Corp and who acquired Beta Inc"
            now = await g.retrieve(q, numbered=True)
            assert has(now, "Bob Lee -[CEO_OF]->")
            then = await g.retrieve(q, numbered=True, known_at=stamp)
            assert has(then, "-[ACQUIRED]->") and not has(then, "Bob Lee")
            assert URL_B not in {e.source_id for e in then.evidence}

    run(go())


def test_provenance_recovers_source_when_as_of_predates_the_article(cfg):
    """Relation dated 2023-09-10, article published 2023-10-07: as_of 09-15 drops the source ids."""

    async def go():
        async with open_graph(USER.namespace, config=cfg) as g:
            await write_article(g, USER, art(URL_A, BODY_A), ext_a(when="2023-09-10"))
            await write_article(g, USER, art(URL_B, BODY_B), ext_b())
            res = await g.retrieve("who acquired Beta Inc", numbered=True, as_of="2023-09-15")
            relation = next(e for e in res.evidence if e.kind == "relation")
            assert relation.source_ids == [] and relation.source_id is None  # the SelfGraph limit
            articles = {URL_A: art(URL_A, BODY_A), URL_B: art(URL_B, BODY_B)}
            passages = [e for e in res.evidence if e.kind == "passage"]

            by_quote = source_for_relation(relation, articles, quote=QUOTE_A, passages=passages)
            assert (by_quote.url, by_quote.how, by_quote.ambiguous) == (URL_A, "quote_body", False)

            by_names = source_for_relation(relation, articles)
            assert (by_names.url, by_names.how) == (URL_A, "endpoints")

            # a current read keeps SelfGraph's own attribution
            now = await g.retrieve("who acquired Beta Inc", numbered=True)
            current = next(e for e in now.evidence if e.kind == "relation")
            assert source_for_relation(current, articles).how == "source_ids"

    run(go())
