"""API settings. Everything a test needs to inject (client, graph opener, catalogs) lives here."""

from __future__ import annotations

import os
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
        )
