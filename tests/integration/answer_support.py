"""Shared fixtures for the answer pipeline tests: SQLite graph, catalog, scripted LLM."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from pathlib import Path

from throughline.answer.catalog import InMemoryCatalog
from throughline.graph import open_graph
from throughline.graph.store import GraphConfig
from throughline.graph.writer import write_article
from throughline.ingest.analyse import ArticleExtraction, ExtractedRelation
from throughline.ingest.corpus import Article
from throughline.llm.bucket import RateLimiter
from throughline.llm.cache import DiskCache
from throughline.llm.client import ClientSettings, LLMClient
from throughline.llm.config import LLMConfig, ModelConfig, ProviderConfig
from throughline.llm.ledger import MemoryLedger
from throughline.llm.providers.fake import FakeProvider
from throughline.workspaces import Workspace

BUILTIN = Workspace(
    id="builtin_multihop",
    name="b",
    kind="builtin",
    read_only=True,
    namespace="builtin_multihop",
)
USER = Workspace(id="one", name="m", kind="user", read_only=False, namespace="user_one")

URL_ACQ = "https://news.test/acme-beta"
URL_CEO = "https://news.test/acme-ceo"
URL_LATE = "https://news.test/acme-late"
BODY_ACQ = (
    "Acme Corp acquired Beta Inc in a deal announced on Monday. "
    "Ann Lee is the CEO of Acme Corp. The purchase price was not disclosed."
)
BODY_LATE = "Bob Lee was named chief executive of Acme Corp, replacing Ann Lee."

ACME = ("Acme Corp", "Organization")
BETA = ("Beta Inc", "Organization")
ANN = ("Ann Lee", "Person")
BOB = ("Bob Lee", "Person")


def article(url: str, body: str, published: str, title: str, outlet: str = "The Wire") -> Article:
    return Article(
        url=url,
        title=title,
        body=body,
        outlet=outlet,
        published_at=datetime.fromisoformat(published).replace(tzinfo=UTC),
    )


def relation(typ, frm, to, when, quote) -> ExtractedRelation:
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


ARTICLES = [
    (
        article(URL_ACQ, BODY_ACQ, "2023-10-07T09:00:00", "Acme buys Beta", "TechCrunch"),
        [
            relation("ACQUIRED", ACME, BETA, "2023-10-07", "Acme Corp acquired Beta Inc"),
            relation("CEO_OF", ANN, ACME, "2023-10-07", "Ann Lee is the CEO of Acme Corp."),
        ],
    ),
    (
        article(URL_LATE, BODY_LATE, "2023-11-20T09:00:00", "Acme names new chief", "The Verge"),
        [relation("CEO_OF", BOB, ACME, "2023-11-20", "Bob Lee was named chief executive")],
    ),
]


def catalog() -> InMemoryCatalog:
    return InMemoryCatalog(a for a, _ in ARTICLES)


def graph_config(tmp_path: Path) -> GraphConfig:
    return GraphConfig(sqlite_path=str(tmp_path / "graph.sqlite"))


async def populate(cfg: GraphConfig, workspace: Workspace = USER, only: list[int] | None = None):
    async with open_graph(workspace.namespace, config=cfg) as g:
        for i, (art, rels) in enumerate(ARTICLES):
            if only is not None and i not in only:
                continue
            ext = ArticleExtraction(url=art.url, relations=rels)
            await write_article(g, workspace, art, ext, builtin_ingest=workspace.kind == "builtin")


class Clock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_client(
    tmp_path: Path, provider: FakeProvider, *, pinned: str = "pin"
) -> tuple[LLMClient, MemoryLedger]:
    models = {
        "m1": ModelConfig("m1", "gemini", rpm=10_000, tpm=10**9, rpd=10**6, thinking={"x": 1}),
        pinned: ModelConfig(pinned, "gemini", rpm=10_000, tpm=10**9, rpd=10**6),
    }
    config = LLMConfig(
        providers={"gemini": ProviderConfig("gemini", "KEY_ENV", "http://example.invalid")},
        models=models,
        roles={"answer": ["m1"], "extraction": ["m1"]},
        pinned_model=pinned,
    )
    clock = Clock()
    ledger = MemoryLedger()
    client = LLMClient(
        config,
        cache=DiskCache(tmp_path / "cache" / "eval", tmp_path / ".cache" / "llm"),
        limiter=RateLimiter(config, clock=clock, sleeper=clock.sleep),
        ledger=ledger,
        providers={"gemini": provider},
        settings=ClientSettings(max_attempts=2),
        clock=clock,
        sleeper=clock.sleep,
        jitter=lambda: 0.0,
    )
    return client, ledger


def numbers_with(prompt: str, needle: str) -> list[int]:
    """Evidence numbers in the prompt whose item text contains ``needle``."""
    return [
        int(m.group(1))
        for m in re.finditer(r"^\[(\d+)\] \(.*?\)\n(.*?)(?=\n\n\[|\n\n|\Z)", prompt, re.M | re.S)
        if needle in m.group(2)
    ]


def run(coro):
    return asyncio.run(coro)
