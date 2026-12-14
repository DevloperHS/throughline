"""Backend-agnostic graph scenarios, run on SQLite in CI and on HydraDB when HYDRADB_LIVE=1."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from selfgraph import SelfGraph

URL_A = "https://news.test/acme-ceo-ann"
URL_B = "https://news.test/acme-ceo-bob"

ENTITIES = [
    {"type": "Organization", "name": "Acme Corp"},
    {"type": "Organization", "name": "Beta Inc"},
    {"type": "Person", "name": "Ann Ray"},
    {"type": "Person", "name": "Bob Lee"},
]


def rel(frm: str, typ: str, to: str, when: str) -> dict:
    return {"from_entity": frm, "type": typ, "to_entity": to, "event_time": when}


async def write_a(graph: SelfGraph) -> None:
    await graph.insert.facts(
        {
            "entities": ENTITIES,
            "relations": [
                rel("organization:acme", "ACQUIRED", "organization:beta", "2023-10-07"),
                rel("person:ann-ray", "CEO_OF", "organization:acme", "2020-01-01"),
            ],
        },
        source_id=URL_A,
    )


async def write_b(graph: SelfGraph) -> None:
    await graph.insert.facts(
        {"relations": [rel("person:bob-lee", "CEO_OF", "organization:acme", "2022-01-01")]},
        source_id=URL_B,
    )


async def now_stamp() -> str:
    """A known-time marker with settle time on both sides (known_at is millisecond based)."""
    await asyncio.sleep(0.05)
    stamp = datetime.now(UTC).isoformat()
    await asyncio.sleep(0.05)
    return stamp


def has(result, text: str) -> bool:
    return text.lower() in str(result.context).lower()


async def check_time_reads(graph: SelfGraph) -> None:
    """as_of hides facts before their event time; known_at reproduces the earlier state."""
    await write_a(graph)
    stamp = await now_stamp()
    await write_b(graph)

    q = "who acquired Beta Inc"
    assert has(await graph.retrieve(q), "Acme Corp -[ACQUIRED]-> Beta Inc")
    assert not has(await graph.retrieve(q, as_of="2023-10-01"), "-[ACQUIRED]->")
    assert has(await graph.retrieve(q, as_of="2023-10-08"), "-[ACQUIRED]->")

    ceo = "who is CEO of Acme Corp"
    assert has(await graph.retrieve(ceo), "Bob Lee -[CEO_OF]-> Acme Corp")
    assert not has(await graph.retrieve(ceo), "Ann Ray -[CEO_OF]->")
    assert has(await graph.retrieve(ceo, as_of="2021-06-01"), "Ann Ray -[CEO_OF]->")
    # known_at: before fact B was written the graph only knew Ann.
    old = await graph.retrieve(ceo, known_at=stamp)
    assert has(old, "Ann Ray -[CEO_OF]->")
    assert not has(old, "Bob Lee")
