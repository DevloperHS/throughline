"""Issue #3: write one fact with an event time to a local HydraDB node and read it back.

Usage: python scripts/hydradb_roundtrip.py [bolt://127.0.0.1:7687]
Reads the token from .hydradb/auth-token (or HYDRADB_TOKEN).
"""

import asyncio
import os
import sys
from pathlib import Path

from selfgraph import HydraDBStore, SelfGraph, entity_id

URI = sys.argv[1] if len(sys.argv) > 1 else "bolt://127.0.0.1:7687"
TOKEN = os.environ.get("HYDRADB_TOKEN") or Path(".hydradb/auth-token").read_text().strip()


async def main() -> int:
    store = HydraDBStore(URI, auth=("neo4j", TOKEN))
    async with SelfGraph(store=store) as graph:
        await graph.insert.facts(
            {
                "entities": [
                    {"type": "Company", "name": "Roundtrip Co"},
                    {"type": "Company", "name": "Probe Ltd"},
                ],
                "relations": [
                    {
                        "from_entity": entity_id("Company", "Roundtrip Co"),
                        "type": "ACQUIRED",
                        "to_entity": entity_id("Company", "Probe Ltd"),
                        "event_time": "2023-10-07",
                    }
                ],
            },
            source_id="https://example.test/roundtrip",
        )
        now = await graph.retrieve("who acquired Probe Ltd")
        early = await graph.retrieve("who acquired Probe Ltd", as_of="2023-10-01")
    print("latest :", "roundtrip" in str(now.context).lower())
    print("as_of before event time:", "roundtrip" in str(early.context).lower())
    ok = "roundtrip" in str(now.context).lower() and "roundtrip" not in str(early.context).lower()
    print("ROUNDTRIP OK" if ok else "ROUNDTRIP FAILED")
    return 0 if ok else 1


sys.exit(asyncio.run(main()))
