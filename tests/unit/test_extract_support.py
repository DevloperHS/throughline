"""Helpers for the extractor tests (no tests here)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from throughline.ingest.candidates import Candidate
from throughline.ingest.corpus import Article

PUBLISHED = datetime(2023, 10, 7, 12, 0, tzinfo=UTC)


def make_article(i: int, body: str | None = None, **kw) -> Article:
    body = body or (
        f"Acme Corp acquired Beta Inc on 2023-09-0{i % 9 + 1}. "
        f"Ann Lee is the CEO of Acme Corp. Story number {i}."
    )
    return Article(
        url=f"https://news.example/{i}",
        title=f"Story {i}",
        body=body,
        published_at=kw.pop("published_at", PUBLISHED),
        **kw,
    )


def fake_candidates(text: str) -> list[Candidate]:
    return [Candidate("Acme Corp", "Organization"), Candidate("Beta Inc", "Organization")]


def good_item(index: int, **over) -> dict:
    item = {
        "article_index": index,
        "entities": [
            {"name": "Acme Corp", "type": "Organization"},
            {"name": "Beta Inc", "type": "Organization"},
            {"name": "Ann Lee", "type": "Person"},
        ],
        "relations": [
            {
                "from": "Acme Corp",
                "type": "ACQUIRED",
                "to": "Beta Inc",
                "date": "2023-09-01",
                "quote": "Acme Corp acquired Beta Inc",
            },
            {
                "from": "Ann Lee",
                "type": "CEO_OF",
                "to": "Acme Corp",
                "date": "",
                "quote": "Ann Lee is the CEO of Acme Corp.",
            },
        ],
    }
    item.update(over)
    return item


def reply(*items: dict) -> str:
    return json.dumps({"articles": list(items)})


def good_reply(n: int) -> str:
    return reply(*[good_item(i + 1) for i in range(n)])
