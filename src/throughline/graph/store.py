"""Graph store factory: one SelfGraph per workspace namespace.

Configuration (names only; values live in the environment, never in the repo):

- ``THROUGHLINE_GRAPH_BACKEND``: ``sqlite`` (default) or ``hydradb``.
- ``THROUGHLINE_GRAPH_SQLITE_PATH``: SQLite file (default ``.cache/graph.sqlite``). One file
  holds every namespace.
- ``HYDRADB_BOLT_URI``: HydraDB Bolt address (default ``bolt://127.0.0.1:7687``).
- ``HYDRADB_TOKEN``: HydraDB token, else the file named by ``HYDRADB_TOKEN_FILE``
  (default ``.hydradb/auth-token``). The token is read when the store is built and never stored.
"""

from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from selfgraph import GraphStore, HydraDBStore, SelfGraph, SQLiteStore

from throughline.graph.schema import build_schema

BACKENDS = ("sqlite", "hydradb")
DEFAULT_SQLITE_PATH = ".cache/graph.sqlite"
DEFAULT_BOLT_URI = "bolt://127.0.0.1:7687"
DEFAULT_TOKEN_FILE = ".hydradb/auth-token"
BUILTIN_WORKSPACE = "builtin_multihop"

_NAMESPACE_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,62}$")
_ID_CLEAN_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class GraphConfig:
    backend: str = "sqlite"
    sqlite_path: str = DEFAULT_SQLITE_PATH
    bolt_uri: str = DEFAULT_BOLT_URI
    token_file: str = DEFAULT_TOKEN_FILE

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GraphConfig:
        e = os.environ if env is None else env
        return cls(
            backend=e.get("THROUGHLINE_GRAPH_BACKEND") or "sqlite",
            sqlite_path=e.get("THROUGHLINE_GRAPH_SQLITE_PATH") or DEFAULT_SQLITE_PATH,
            bolt_uri=e.get("HYDRADB_BOLT_URI") or DEFAULT_BOLT_URI,
            token_file=e.get("HYDRADB_TOKEN_FILE") or DEFAULT_TOKEN_FILE,
        )


def namespace_for_workspace(workspace_id: str) -> str:
    """Namespace for a workspace id: the built-in one keeps its name, users get ``user_<id>``."""
    if workspace_id == BUILTIN_WORKSPACE:
        return BUILTIN_WORKSPACE
    slug = _ID_CLEAN_RE.sub("_", workspace_id.lower()).strip("_")
    if not slug:
        raise ValueError("workspace id has no usable characters")
    return validate_namespace(f"user_{slug}"[:63])


def validate_namespace(namespace: str) -> str:
    """Accept lowercase letters, digits and underscores (max 63); SelfGraph itself allows more."""
    if not _NAMESPACE_RE.match(namespace):
        raise ValueError(f"invalid namespace {namespace!r}: use [a-z0-9_], up to 63 characters")
    return namespace


def read_token(env: Mapping[str, str] | None, token_file: str) -> str:
    """Token from ``HYDRADB_TOKEN`` or the token file; raises if neither is present."""
    e = os.environ if env is None else env
    token = e.get("HYDRADB_TOKEN", "").strip()
    if not token:
        path = Path(token_file)
        if path.is_file():
            token = path.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("no HydraDB token: set HYDRADB_TOKEN or provide the token file")
    return token


def build_store(
    config: GraphConfig, *, backend: str | None = None, env: Mapping[str, str] | None = None
) -> GraphStore:
    """Build (but do not connect) the configured store."""
    chosen = (backend or config.backend).lower()
    if chosen == "sqlite":
        return SQLiteStore(config.sqlite_path)
    if chosen == "hydradb":
        return HydraDBStore(config.bolt_uri, auth=("neo4j", read_token(env, config.token_file)))
    raise ValueError(f"unknown graph backend {chosen!r}; expected one of {BACKENDS}")


@asynccontextmanager
async def open_graph(
    workspace_namespace: str,
    *,
    backend: str | None = None,
    config: GraphConfig | None = None,
    env: Mapping[str, str] | None = None,
) -> AsyncIterator[SelfGraph]:
    """Open a SelfGraph on the workspace namespace with the fixed schema and supersede mode."""
    namespace = validate_namespace(workspace_namespace)
    cfg = config or GraphConfig.from_env(env)
    store = build_store(cfg, backend=backend, env=env)
    graph = SelfGraph(
        store,
        namespace=namespace,
        schema=build_schema(),
        contradiction="supersede",
    )
    async with graph:
        yield graph
