"""One lazily opened graph handle per workspace, closed together on shutdown."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import Any

from throughline.api.settings import GraphOpener, Settings
from throughline.graph import open_graph
from throughline.graph.store import GraphConfig
from throughline.workspaces import Workspace


class GraphPool:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._opener: GraphOpener = settings.graph_opener or self._default_opener
        self._stack = AsyncExitStack()
        self._graphs: dict[str, Any] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _default_opener(self, workspace: Workspace):
        cfg = self._settings.graph_config or GraphConfig.from_env()
        return open_graph(workspace.namespace, backend=self._settings.graph_backend, config=cfg)

    async def get(self, workspace: Workspace) -> Any:
        graph = self._graphs.get(workspace.id)
        if graph is not None:
            return graph
        lock = self._locks.setdefault(workspace.id, asyncio.Lock())
        async with lock:
            graph = self._graphs.get(workspace.id)
            if graph is None:
                graph = await self._stack.enter_async_context(self._opener(workspace))
                self._graphs[workspace.id] = graph
            return graph

    @property
    def open_ids(self) -> list[str]:
        return sorted(self._graphs)

    async def close(self) -> None:
        self._graphs.clear()
        try:
            await self._stack.aclose()
        finally:
            self._stack = AsyncExitStack()
