"""Helpers for the add-sources tests: fake fetcher, scripted extraction, app builder."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from fastapi.testclient import TestClient

from throughline.api.app import create_app
from throughline.api.settings import Settings
from throughline.graph.store import GraphConfig
from throughline.ingest.candidates import Candidate
from throughline.ingest.fetch import FetchResult
from throughline.ingest.pipeline import SourcesService
from throughline.ingest.quota import IngestConfig
from throughline.llm.bucket import RateLimiter
from throughline.llm.cache import DiskCache
from throughline.llm.client import ClientSettings, LLMClient
from throughline.llm.config import LLMConfig, ModelConfig, ProviderConfig
from throughline.llm.ledger import MemoryLedger
from throughline.llm.providers.fake import FakeProvider


def page(n: int, date: str | None = "2023-10-07", title: str | None = None) -> str:
    """An article page with enough English text; ``n`` makes the text unique."""
    title = title or f"Story {n}"
    ld = (
        f'<script type="application/ld+json">{{"@type":"NewsArticle",'
        f'"datePublished":"{date}T09:00:00+00:00"}}</script>'
        if date
        else ""
    )
    paras = [
        f"Acme Corp acquired Beta Inc in a deal announced on Monday, as reported in story {n}.",
        "Ann Lee is the CEO of Acme Corp and said the combined company would keep its staff.",
        "The companies said the purchase price was not disclosed and that regulators in several "
        "countries would be asked to review the transaction over the coming weeks and months.",
        "Analysts noted that earlier deals of this kind have often taken longer to integrate than "
        "the firms promised their shareholders and customers at the time they were announced.",
        f"Shares of both companies moved in early trading, and a spokesperson for the buyer said "
        f"that story number {n} would be followed by a full filing with the exchange this week.",
        "Not everyone was convinced, however, and several investors asked how the combined firm "
        "would handle overlapping products, offices and the customers who depend on both brands.",
    ]
    body = "".join(f"<p>{p}</p>" for p in paras)
    return (
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{title} | The Wire"
        f"</title><meta property='og:site_name' content='The Wire'>{ld}</head><body><article>"
        f"<h1>{title}</h1>{body}</article></body></html>"
    )


def url(n: int) -> str:
    return f"https://news.test/story-{n}"


def ok_fetch(u: str, html: str) -> FetchResult:
    return FetchResult(u, 200, html, None, len(html), 0.01)


def bad_fetch(u: str, reason: str) -> FetchResult:
    return FetchResult(u, 0, None, reason, 0, 0.01)


@dataclass
class FakeFetcher:
    pages: dict[str, FetchResult] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def __call__(self, u: str) -> FetchResult:
        self.calls.append(u)
        return self.pages.get(u) or bad_fetch(u, "unreachable")

    def add(self, n: int, date: str | None = "2023-10-07") -> str:
        u = url(n)
        self.pages[u] = ok_fetch(u, page(n, date))
        return u


def fake_candidates(text: str) -> list[Candidate]:
    return [Candidate("Acme Corp", "Organization"), Candidate("Beta Inc", "Organization")]


def item(index: int) -> dict:
    return {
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
                "date": "",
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


def good(call) -> str:
    n = call.prompt.count("=== ARTICLE ")
    return json.dumps({"articles": [item(i + 1) for i in range(n)]})


class Clock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_client(
    tmp_path: Path, provider: FakeProvider, *, rpd: int = 10**6, chain=("m1", "pin")
) -> tuple[LLMClient, MemoryLedger]:
    """Extraction chain ``m1`` then the eval-pinned ``pin`` (which ingestion must never use)."""
    models = {
        "m1": ModelConfig("m1", "gemini", rpm=10_000, tpm=10**9, rpd=rpd),
        "pin": ModelConfig("pin", "gemini", rpm=10_000, tpm=10**9, rpd=10**6),
    }
    config = LLMConfig(
        providers={"gemini": ProviderConfig("gemini", "KEY_ENV", "http://example.invalid")},
        models=models,
        roles={"answer": ["m1"], "extraction": list(chain)},
        pinned_model="pin",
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


@dataclass
class Env:
    http: TestClient
    app: object
    svc: SourcesService
    fetcher: FakeFetcher
    provider: FakeProvider
    client: LLMClient
    cfg: GraphConfig

    def post(self, ws: str = "my", **body):
        return self.http.post(f"/api/workspaces/{ws}/sources", json=body)

    def wait(self, job_id: int, timeout: float = 20.0) -> dict:
        end = time.time() + timeout
        while time.time() < end:
            view = self.http.get(f"/api/jobs/{job_id}").json()
            if view["done"]:
                return view
            time.sleep(0.02)
        raise AssertionError("job did not finish")

    def add(self, *urls: str, ws: str = "my") -> dict:
        res = self.post(ws, urls=list(urls))
        assert res.status_code == 202, res.text
        return self.wait(res.json()["job_id"])

    def rows(self, ws: str = "my") -> dict[str, dict]:
        items = self.http.get(f"/api/workspaces/{ws}/sources").json()["items"]
        return {r["source_url"]: r for r in items}


def build(tmp_path: Path, *, cap: int = 300, pack: int = 3, rpd: int = 10**6, provider=None):
    """An app on SQLiteStore with a fake fetcher and the scripted provider (no network)."""
    provider = provider or FakeProvider(responder=good)
    client, _ = make_client(tmp_path, provider, rpd=rpd)
    cfg = GraphConfig(sqlite_path=str(tmp_path / "graph.sqlite"))
    settings = Settings(
        db_path=str(tmp_path / "app.db"), graph_backend="sqlite", graph_config=cfg, client=client
    )
    app = create_app(settings)
    fetcher = FakeFetcher()
    ctx = app.state.ctx
    svc = SourcesService(
        ctx.repo,
        ctx.client,
        ctx.pool.get,
        fetcher=fetcher,
        candidates=fake_candidates,
        config=IngestConfig(daily_extraction_cap=cap, pack_size=pack),
    )
    app.state.sources_service = svc
    http = TestClient(app, raise_server_exceptions=False)
    return Env(http, app, svc, fetcher, provider, client, cfg)
