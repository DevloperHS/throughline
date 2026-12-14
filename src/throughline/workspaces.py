"""Workspace registry: the read-only built-in news workspace and the writable user one.

The registry comes from ``config/workspaces.toml``. For the built-in workspace the article
count and date range are computed from the raw corpus; the values cached in the config are used
only when the raw file is missing, and the workspace is then flagged ``verified=False``.
No database is touched here (the app database arrives with issue #13).
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from throughline.graph.store import namespace_for_workspace, validate_namespace
from throughline.ingest.corpus import date_range, load_corpus

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "workspaces.toml"

BUILTIN_ID = "builtin_multihop"
USER_ID = "my"


class ReadOnlyWorkspaceError(PermissionError):
    """Raised when something tries to write to a read-only workspace."""


@dataclass(frozen=True)
class ExampleQuestion:
    question: str
    question_type: str
    gold_answer: str
    query_index: int


@dataclass(frozen=True)
class Workspace:
    id: str
    name: str
    kind: str  # "builtin" | "user"
    read_only: bool
    namespace: str
    min_published: date | None = None
    max_published: date | None = None
    article_count: int = 0
    verified: bool = True  # False when counts come from the config cache, not the raw file
    examples: tuple[ExampleQuestion, ...] = field(default=())


def require_writable(workspace: Workspace) -> Workspace:
    """Return the workspace if it accepts writes, else raise ReadOnlyWorkspaceError."""
    if workspace.read_only:
        raise ReadOnlyWorkspaceError(f"workspace {workspace.id!r} is read-only")
    return workspace


def _examples(section: dict) -> tuple[ExampleQuestion, ...]:
    return tuple(
        ExampleQuestion(
            question=q["question"],
            question_type=q["question_type"],
            gold_answer=q["gold_answer"],
            query_index=int(q["query_index"]),
        )
        for q in section.get("questions", [])
    )


def _builtin(entry: dict, raw_dir: Path, corpus_file: str) -> Workspace:
    corpus_path = raw_dir / corpus_file
    cached = entry.get("cached", {})
    if corpus_path.exists():
        articles = load_corpus(corpus_path)
        rng = date_range(articles)
        lo, hi = rng if rng else (None, None)
        count, verified = len(articles), True
    else:
        lo = date.fromisoformat(cached["min_published"]) if "min_published" in cached else None
        hi = date.fromisoformat(cached["max_published"]) if "max_published" in cached else None
        count, verified = int(cached.get("article_count", 0)), False
    return Workspace(
        id=entry["id"],
        name=entry["name"],
        kind="builtin",
        read_only=True,
        namespace=validate_namespace(namespace_for_workspace(entry["id"])),
        min_published=lo,
        max_published=hi,
        article_count=count,
        verified=verified,
        examples=_examples(entry.get("examples", {})),
    )


def _user(entry: dict) -> Workspace:
    return Workspace(
        id=entry["id"],
        name=entry["name"],
        kind="user",
        read_only=False,
        namespace=validate_namespace(namespace_for_workspace(entry["id"])),
        examples=_examples(entry.get("examples", {})),
    )


def load_workspaces(config_path: Path | str = DEFAULT_CONFIG) -> dict[str, Workspace]:
    """Load the registry keyed by workspace id, built-in first."""
    config_path = Path(config_path)
    cfg = tomllib.loads(config_path.read_text(encoding="utf-8"))
    dataset = cfg.get("dataset", {})
    raw_dir = ROOT / dataset.get("raw_dir", "data/raw")
    corpus_file = dataset.get("files", {}).get("corpus", {}).get("name", "corpus.json")
    out: dict[str, Workspace] = {}
    for entry in cfg.get("workspace", []):
        ws = _builtin(entry, raw_dir, corpus_file) if entry["kind"] == "builtin" else _user(entry)
        if ws.id in out:
            raise ValueError(f"duplicate workspace id {ws.id!r}")
        out[ws.id] = ws
    return out
