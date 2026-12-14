"""Graph store behaviour on SelfGraph's embedded SQLiteStore (no network)."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("selfgraph")

from throughline.graph import open_graph  # noqa: E402
from throughline.graph.store import GraphConfig  # noqa: E402

from . import graph_scenarios as sc  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    return GraphConfig(sqlite_path=str(tmp_path / "graph.sqlite"))


def run(coro):
    return asyncio.run(coro)


def test_as_of_and_known_at(cfg):
    async def go():
        async with open_graph("ws_time", config=cfg) as g:
            await sc.check_time_reads(g)

    run(go())


def test_namespace_isolation(cfg):
    async def go():
        async with open_graph("user_one", config=cfg) as g1:
            await sc.write_a(g1)
        async with open_graph("user_two", config=cfg) as g2:
            res = await g2.retrieve("who acquired Beta Inc")
            assert res.reason == "empty_graph"
            assert "acme" not in str(res.context).lower()
        async with open_graph("user_one", config=cfg) as g1:
            assert sc.has(await g1.retrieve("who acquired Beta Inc"), "-[ACQUIRED]->")

    run(go())


def test_single_valued_relation_supersedes_and_retires_older(cfg):
    async def go():
        async with open_graph("ws_sup", config=cfg) as g:
            await sc.write_a(g)
            await sc.write_b(g)
            rels = (await g.relations.list(type="CEO_OF", include_invalidated=True)).items
            current = [r for r in rels if r.is_current]
            assert [r.from_entity for r in current] == ["person:bob-lee"]
            old = [r for r in rels if not r.is_current]
            assert [r.from_entity for r in old] == ["person:ann-ray"]
            assert old[0].invalidated_by == current[0].id

    run(go())


def test_multi_valued_relation_keeps_both(cfg):
    async def go():
        async with open_graph("ws_multi", config=cfg) as g:
            await sc.write_a(g)
            await g.insert.facts(
                {
                    "relations": [
                        sc.rel("organization:acme", "ACQUIRED", "organization:beta", "2023-10-07"),
                        sc.rel("person:bob-lee", "REPORTED", "organization:acme", "2023-11-01"),
                        sc.rel("person:ann-ray", "REPORTED", "organization:acme", "2023-11-02"),
                    ]
                },
                source_id=sc.URL_B,
            )
            rels = (await g.relations.list(type="REPORTED")).items
            assert all(r.is_current for r in rels) and len(rels) == 2

    run(go())


def test_check_answerable_known_and_unknown(cfg):
    async def go():
        async with open_graph("ws_ans", config=cfg) as g:
            await sc.write_a(g)
            known = await g.check_answerable("who acquired Beta Inc")
            assert known.verdict == "answerable"
            unknown = await g.check_answerable("what did Zorblax announce")
            assert unknown.verdict == "not_answerable"
            assert "zorblax" in unknown.missing
            # as_of before any fact: the same known question is not answerable.
            early = await g.check_answerable("who acquired Beta Inc", as_of="2019-01-01")
            assert early.verdict == "not_answerable"

    run(go())


def test_numbered_evidence_maps_to_source_url_and_passage(cfg):
    text = "Acme Corp acquired Beta Inc in October 2023."

    async def go():
        async with open_graph("ws_ev", config=cfg) as g:
            facts = {
                "entities": [sc.ENTITIES[0], sc.ENTITIES[1]],
                "relations": [
                    sc.rel("organization:acme", "ACQUIRED", "organization:beta", "2023-10-07")
                ],
            }
            await g.insert.text(text, source_id=sc.URL_A, facts=facts, event_time="2023-10-07")
            res = await g.retrieve("who acquired Beta Inc", numbered=True)
            by_kind = {e.kind: e for e in res.evidence}
            assert [e.n for e in res.evidence] == list(range(1, len(res.evidence) + 1))
            assert by_kind["passage"].text == text
            assert by_kind["passage"].source_id == sc.URL_A
            assert by_kind["passage"].source_version
            assert by_kind["relation"].source_ids == [sc.URL_A]
            n = by_kind["passage"].n
            ok = await g.check_citations(f"Acme Corp acquired Beta Inc [{n}].", res)
            assert ok.ok
            bad = await g.check_citations("Acme Corp acquired Beta Inc.", res)
            assert bad.uncited and not bad.ok

    run(go())


def test_facts_only_graph_has_no_passages(cfg):
    async def go():
        async with open_graph("ws_nop", config=cfg) as g:
            await sc.write_a(g)
            res = await g.retrieve("who acquired Beta Inc", numbered=True)
            assert "passage" not in {e.kind for e in res.evidence}
            assert all(e.source_id == sc.URL_A for e in res.evidence)

    run(go())


def test_as_of_before_ingest_drops_source_ids(cfg):
    """Real behaviour: an as_of earlier than the write time reads relations with no source ids."""

    async def go():
        async with open_graph("ws_src", config=cfg) as g:
            await sc.write_a(g)
            res = await g.retrieve("who acquired Beta Inc", numbered=True, as_of="2023-11-01")
            rel_ev = [e for e in res.evidence if e.kind == "relation"]
            assert rel_ev and all(e.source_ids == [] for e in rel_ev)

    run(go())
