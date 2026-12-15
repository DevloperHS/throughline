"""API settings. Everything a test needs to inject (client, graph opener, catalogs) lives here."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any

from throughline.answer.catalog import SourceCatalog
from throughline.answer.config import AnswerConfig
from throughline.db.repo import default_db_path
from throughline.graph.store import BACKENDS, GraphConfig
from throughline.workspaces import Workspace

GraphOpener = Callable[[Workspace], AbstractAsyncContextManager[Any]]
CatalogFactory = Callable[[Workspace], SourceCatalog]

DEFAULT_MAX_ASKS = 2
GRAPH_PROBE_SECONDS = 8.0


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes")


def _opt_int(value: str | None) -> int | None:
    try:
        return max(0, int(value)) if value not in (None, "") else None
    except ValueError:
        return None


def _int(value: str | None, default: int) -> int:
    try:
        return max(1, int(value)) if value else default
    except ValueError:
        return default


@dataclass
class Settings:
    db_path: str = field(default_factory=default_db_path)
    graph_backend: str = "sqlite"
    eval_enabled: bool = False
    max_concurrent_asks: int = DEFAULT_MAX_ASKS
    graph_config: GraphConfig | None = None
    # Injection points (tests): an LLM client, a graph opener, a catalog factory, answer config.
    client: Any = None
    graph_opener: GraphOpener | None = None
    catalog_factory: CatalogFactory | None = None
    answer_config: AnswerConfig | None = None
    answerable_gate: bool | None = None
    max_watches: int = 10  # per workspace (env THROUGHLINE_MAX_WATCHES)
    # --- public hosting (D-180 to D-199); every field is off or neutral by default -------------
    hosted: bool = False  # THROUGHLINE_HOSTED=1
    replay_only: bool = False  # THROUGHLINE_REPLAY_ONLY=1: hosted-style key handling, no hosting
    demo_key: str | None = field(default=None, repr=False)  # THROUGHLINE_DEMO_KEY
    demo_daily_cap: int = 30  # THROUGHLINE_DEMO_DAILY_CAP: provider calls a day, all visitors
    demo_ip_cap: int = 5  # THROUGHLINE_DEMO_IP_CAP: provider calls a day per visitor address
    max_urls: int | None = None  # THROUGHLINE_MAX_URLS (hosted default 5)
    write_rate_per_min: int | None = None  # THROUGHLINE_WRITE_RATE (hosted default 20)
    max_body_bytes: int | None = None  # THROUGHLINE_MAX_BODY_BYTES (hosted 256 KB, else 4 MB)
    max_workspaces: int = 200  # THROUGHLINE_MAX_WORKSPACES, session workspaces per instance
    idle_hours: float = 24.0  # THROUGHLINE_IDLE_HOURS before a session workspace is deleted
    proxy_hops: int = 1  # THROUGHLINE_PROXY_HOPS: proxies in front (X-Forwarded-For)
    llm_cache_dir: str | None = None  # THROUGHLINE_LLM_CACHE_DIR: writable reply cache
    demo_cache_dir: str | None = None  # THROUGHLINE_DEMO_CACHE_DIR: shipped replies
    llm_config: Any = None  # tests: an LLMConfig
    provider_factory: Any = None  # tests: (ProviderConfig, key) -> Provider
    clock: Callable[[], float] = field(default=time.time, repr=False)

    @property
    def hosted_like(self) -> bool:
        return self.hosted or self.replay_only

    @property
    def effective_max_urls(self) -> int | None:
        return self.max_urls if self.max_urls is not None else (5 if self.hosted else None)

    @property
    def effective_write_rate(self) -> int:
        if self.write_rate_per_min is not None:
            return self.write_rate_per_min
        return 20 if self.hosted else 0

    @property
    def effective_max_body(self) -> int:
        if self.max_body_bytes is not None:
            return self.max_body_bytes
        return 256 * 1024 if self.hosted else 4 * 1024 * 1024

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        backend = (e.get("THROUGHLINE_GRAPH_BACKEND") or "sqlite").lower()
        if backend not in BACKENDS:
            raise ValueError(f"THROUGHLINE_GRAPH_BACKEND must be one of {BACKENDS}")
        try:
            max_asks = int(e.get("THROUGHLINE_MAX_CONCURRENT_ASKS") or DEFAULT_MAX_ASKS)
        except ValueError:
            max_asks = DEFAULT_MAX_ASKS
        return cls(
            db_path=default_db_path(e),
            graph_backend=backend,
            eval_enabled=(e.get("THROUGHLINE_EVAL") or "").lower() in ("1", "true", "yes"),
            max_concurrent_asks=max(1, max_asks),
            max_watches=_int(e.get("THROUGHLINE_MAX_WATCHES"), 10),
            graph_config=GraphConfig.from_env(e),
            hosted=_flag(e.get("THROUGHLINE_HOSTED")),
            replay_only=_flag(e.get("THROUGHLINE_REPLAY_ONLY")),
            demo_key=(e.get("THROUGHLINE_DEMO_KEY") or "").strip() or None,
            demo_daily_cap=_opt_int(e.get("THROUGHLINE_DEMO_DAILY_CAP")) or 30,
            demo_ip_cap=_opt_int(e.get("THROUGHLINE_DEMO_IP_CAP")) or 5,
            max_urls=_opt_int(e.get("THROUGHLINE_MAX_URLS")),
            write_rate_per_min=_opt_int(e.get("THROUGHLINE_WRITE_RATE")),
            max_body_bytes=_opt_int(e.get("THROUGHLINE_MAX_BODY_BYTES")),
            max_workspaces=_int(e.get("THROUGHLINE_MAX_WORKSPACES"), 200),
            idle_hours=float(_int(e.get("THROUGHLINE_IDLE_HOURS"), 24)),
            proxy_hops=_opt_int(e.get("THROUGHLINE_PROXY_HOPS")) or 1,
            llm_cache_dir=e.get("THROUGHLINE_LLM_CACHE_DIR") or None,
            demo_cache_dir=e.get("THROUGHLINE_DEMO_CACHE_DIR") or None,
        )
