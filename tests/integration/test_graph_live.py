"""Live HydraDB checks. Skipped unless HYDRADB_LIVE=1 and a node answers on the Bolt port."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

pytest.importorskip("selfgraph")

from throughline.graph import open_graph  # noqa: E402

from . import graph_scenarios as sc  # noqa: E402

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("HYDRADB_LIVE") != "1", reason="set HYDRADB_LIVE=1"),
]


def ns() -> str:
    return f"live_{uuid.uuid4().hex[:12]}"


def test_live_time_reads_and_supersede():
    async def go():
        async with open_graph(ns(), backend="hydradb") as g:
            await sc.check_time_reads(g)
            rels = (await g.relations.list(type="CEO_OF", include_invalidated=True)).items
            assert [r.from_entity for r in rels if r.is_current] == ["person:bob-lee"]
            assert (await g.check_answerable("who acquired Beta Inc")).verdict == "answerable"

    asyncio.run(go())


def test_live_namespace_isolation():
    async def go():
        a, b = ns(), ns()
        async with open_graph(a, backend="hydradb") as g1:
            await sc.write_a(g1)
        async with open_graph(b, backend="hydradb") as g2:
            res = await g2.retrieve("who acquired Beta Inc")
            assert res.reason == "empty_graph"
        async with open_graph(a, backend="hydradb") as g1:
            assert sc.has(await g1.retrieve("who acquired Beta Inc"), "-[ACQUIRED]->")

    asyncio.run(go())
