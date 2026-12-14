"""Graph writer on a live HydraDB. Skipped unless HYDRADB_LIVE=1 and a node answers."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

pytest.importorskip("selfgraph")

from throughline.graph import open_graph  # noqa: E402
from throughline.graph.writer import write_article  # noqa: E402
from throughline.workspaces import Workspace  # noqa: E402

from .test_graph_writer_sqlite import BODY_A, URL_A, art, ext_a, has  # noqa: E402

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("HYDRADB_LIVE") != "1", reason="set HYDRADB_LIVE=1"),
]


def test_live_write_retrieve_noop_and_replace():
    namespace = f"live_{uuid.uuid4().hex[:12]}"
    ws = Workspace(id=namespace, name="live", kind="user", read_only=False, namespace=namespace)
    new_body = "Acme Corp dropped its offer for Beta Inc after regulators objected."

    async def go():
        async with open_graph(namespace, backend="hydradb") as g:
            first = await write_article(g, ws, art(URL_A, BODY_A), ext_a())
            assert first.status == "created" and first.relations_written == 1
            res = await g.retrieve("who acquired Beta Inc", numbered=True)
            passage = next(e for e in res.evidence if e.kind == "passage")
            assert passage.source_id == URL_A and "purchase price" in passage.text
            assert has(res, "Acme Corp -[ACQUIRED]-> Beta Inc")
            assert not has(
                await g.retrieve("who acquired Beta Inc", as_of="2023-09-01"), "ACQUIRED"
            )

            again = await write_article(g, ws, art(URL_A, BODY_A), ext_a())
            assert again.unchanged and again.relations_written == 0

            changed = await write_article(g, ws, art(URL_A, new_body), None)
            assert changed.status == "updated"
            res = await g.retrieve("what happened with Beta Inc", numbered=True)
            assert [e.text for e in res.evidence if e.kind == "passage"] == [new_body]

            # as_of before the article date: SelfGraph gives the relation no source ids
            old = await g.retrieve("who acquired Beta Inc", numbered=True, as_of="2023-09-15")
            rel = next(e for e in old.evidence if e.kind == "relation")
            assert rel.source_ids == []

    asyncio.run(go())
