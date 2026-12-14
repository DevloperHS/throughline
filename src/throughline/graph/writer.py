"""Graph writer: one article plus its extraction into a workspace namespace (SPEC 5, 6.1).

Every article goes in with ONE ``graph.insert.text(body, source_id=url, event_time=published,
metadata=..., facts=..., replace_source=True)`` call. With ``facts`` SelfGraph runs no extractor
and no LLM; it stores the body as chunks (retrievable passages), the entities and the typed
relations. Each relation carries its own ``event_time`` (the extractor already fell back to the
article date) and evidence that cites the article URL with the supporting quote.

Behaviour verified by execution (see ``docs/selfgraph-notes.md`` and ``tests/``):

- the result ``status`` is ``created``, ``updated`` or ``unchanged`` even when ``facts`` is given;
  the same body again is a no-op (nothing is written, the ``source_unchanged`` warning may or may
  not be present, so we read ``status``);
- changed text under the same ``source_id`` with ``replace_source=True`` retires what the old
  version alone stated and stops quoting its passages;
- ``facts={"entities": [], "relations": []}`` keeps the extractor out, so a failed or empty
  extraction still stores the text as passages (without it SelfGraph would run spaCy and write
  junk relations).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from throughline.graph.batching import make_entity_id, split_facts
from throughline.ingest.analyse import ArticleExtraction
from throughline.ingest.corpus import Article
from throughline.workspaces import Workspace, require_writable

try:  # chunk count is informational; the helper is documented in SelfGraph's chunking page
    from selfgraph.extraction import chunk_text as _chunk_text
except Exception:  # pragma: no cover - older SelfGraph
    _chunk_text = None

# Overridable in tests; production values come from batching.py (HydraDB #1476).
MAX_RELATIONS_PER_CALL = 999
MAX_ENTITIES_PER_CALL = 999


class NamespaceMismatchError(ValueError):
    """The graph is not bound to the workspace's namespace."""


@dataclass
class WriteResult:
    url: str
    status: str  # created | updated | unchanged
    entities_written: int = 0
    relations_written: int = 0
    chunks_written: int | None = None
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)  # "code: message" from SelfGraph
    extraction: str = "ok"  # ok | empty | failed (empty/failed: text stored, no facts)
    note: str = ""

    @property
    def unchanged(self) -> bool:
        return self.status == "unchanged"

    @property
    def facts_written(self) -> bool:
        return self.relations_written > 0


@dataclass
class WriteError:
    url: str
    error: str


@dataclass
class WriteSummary:
    results: list[WriteResult] = field(default_factory=list)
    errors: list[WriteError] = field(default_factory=list)
    seconds: float = 0.0

    def _count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)

    @property
    def created(self) -> int:
        return self._count("created")

    @property
    def updated(self) -> int:
        return self._count("updated")

    @property
    def unchanged(self) -> int:
        return self._count("unchanged")

    @property
    def entities_written(self) -> int:
        return sum(r.entities_written for r in self.results)

    @property
    def relations_written(self) -> int:
        return sum(r.relations_written for r in self.results)

    @property
    def total(self) -> int:
        return len(self.results) + len(self.errors)


# --- guards ------------------------------------------------------------------------------------
def check_target(graph: Any, workspace: Workspace, *, builtin_ingest: bool = False) -> None:
    """Raise unless this graph may be written for this workspace.

    - A read-only workspace raises ``ReadOnlyWorkspaceError`` unless ``builtin_ingest=True``, which
      only the built-in ingest job passes, and only for a built-in workspace.
    - The graph's namespace must equal the workspace's namespace, so user data never lands in the
      built-in namespace or the reverse.
    """
    if builtin_ingest:
        if workspace.kind != "builtin":
            raise ValueError("builtin_ingest=True is only valid for the built-in workspace")
    else:
        require_writable(workspace)
    namespace = getattr(graph, "namespace", None)
    if namespace != workspace.namespace:
        raise NamespaceMismatchError(
            f"graph namespace {namespace!r} does not match workspace "
            f"{workspace.id!r} namespace {workspace.namespace!r}"
        )


# --- payload -----------------------------------------------------------------------------------
def _iso(article: Article) -> str | None:
    return article.published_at.isoformat() if article.published_at else None


def article_metadata(article: Article) -> dict[str, Any]:
    """Source metadata: JSON values only, unset fields left out."""
    meta = {
        "title": article.title,
        "outlet": article.outlet,
        "published_at": _iso(article),
        "author": article.author,
        "category": article.category,
    }
    return {k: v for k, v in meta.items() if v not in (None, "")}


def build_facts(article: Article, extraction: ArticleExtraction | None) -> dict[str, Any]:
    """The ``facts`` payload: entities and relations, ids only from ``entity_id``.

    Relation endpoints missing from ``extraction.entities`` are added so a batch never references
    an entity that is not in it. A failed extraction gives an empty payload.
    """
    if extraction is None or extraction.failed or not extraction.relations:
        return {"entities": [], "relations": []}

    entities: dict[str, dict[str, Any]] = {}

    def add(type_: str, name: str) -> str:
        eid = make_entity_id(type_, name)
        entities.setdefault(eid, {"id": eid, "type": type_, "name": name})
        return eid

    for ent in extraction.entities:
        add(ent.type, ent.name)

    default_time = _iso(article)
    relations: list[dict[str, Any]] = []
    for rel in extraction.relations:
        row: dict[str, Any] = {
            "from_entity": add(rel.from_type, rel.from_name),
            "type": rel.type,
            "to_entity": add(rel.to_type, rel.to_name),
        }
        when = rel.event_date or default_time
        if when:
            row["event_time"] = when
        if rel.quote:
            row["evidence"] = [{"source_id": article.url, "quote": rel.quote}]
        relations.append(row)
    return {"entities": list(entities.values()), "relations": relations}


def _extraction_state(extraction: ArticleExtraction | None) -> tuple[str, str]:
    if extraction is None:
        return "empty", "no extraction supplied; text stored as passages only"
    if extraction.failed:
        why = extraction.reason or "failed"
        return "failed", f"extraction failed ({why}); text stored as passages only"
    if not extraction.relations:
        return "empty", "extraction found no relations; text stored as passages only"
    return "ok", ""


def _count_written(result: Any, which: str) -> int:
    outcomes = getattr(result, "outcomes", None)
    if isinstance(outcomes, dict) and which in outcomes:
        row = outcomes[which]
        return int(row.get("created", 0)) + int(row.get("updated", 0))
    return len(getattr(result, which, []) or [])


def _warnings(result: Any) -> list[str]:
    return [f"{w.code}: {w.message}" for w in (getattr(result, "warnings", None) or [])]


def _chunk_count(body: str) -> int | None:
    if _chunk_text is None:
        return None
    try:
        return len(_chunk_text(body))
    except Exception:  # pragma: no cover - informational only
        return None


# --- write -------------------------------------------------------------------------------------
async def write_article(
    graph: Any,
    workspace: Workspace,
    article: Article,
    extraction: ArticleExtraction | None,
    *,
    builtin_ingest: bool = False,
) -> WriteResult:
    """Write one article and its extraction. Idempotent per URL (see module docstring)."""
    check_target(graph, workspace, builtin_ingest=builtin_ingest)
    if not article.url.strip():
        raise ValueError("article has no URL (the source id)")
    if not article.body.strip():
        raise ValueError(f"article {article.url} has an empty body")

    started = time.perf_counter()
    state, note = _extraction_state(extraction)
    facts = build_facts(article, extraction)
    if (
        len(facts["relations"]) > MAX_RELATIONS_PER_CALL
        or len(facts["entities"]) > MAX_ENTITIES_PER_CALL
    ):
        # Cannot happen with the 25-relation cap per article, but never send HydraDB 1,000+ rows.
        batches = split_facts(
            facts, max_relations=MAX_RELATIONS_PER_CALL, max_entities=MAX_ENTITIES_PER_CALL
        )
    else:
        batches = [facts]
    first, rest = batches[0], batches[1:]

    result = await graph.insert.text(
        article.body,
        source_id=article.url,
        event_time=_iso(article),
        metadata=article_metadata(article),
        facts=first,
        replace_source=True,
    )
    status = str(getattr(result, "status", "created"))
    entities = _count_written(result, "entities")
    relations = _count_written(result, "relations")
    warnings = _warnings(result)

    if status != "unchanged":
        # Only reached for > 999 relations or entities: the remaining batches follow, entities
        # first, and cite the same source.
        for batch in rest:
            extra = await graph.insert.facts(batch, source_id=article.url, event_time=_iso(article))
            entities += _count_written(extra, "entities")
            relations += _count_written(extra, "relations")
            warnings += _warnings(extra)

    if status == "unchanged":
        entities = relations = 0
    return WriteResult(
        url=article.url,
        status=status,
        entities_written=entities,
        relations_written=relations,
        chunks_written=None if status == "unchanged" else _chunk_count(article.body),
        seconds=time.perf_counter() - started,
        warnings=warnings,
        extraction=state,
        note=note,
    )


Progress = Callable[[int, int, "WriteResult | WriteError"], None]


async def write_articles(
    graph: Any,
    workspace: Workspace,
    items: Iterable[tuple[Article, ArticleExtraction | None]],
    *,
    builtin_ingest: bool = False,
    concurrency: int = 1,
    progress: Progress | None = None,
) -> WriteSummary:
    """Write many articles. A single article error is recorded and the run continues.

    Writes are sequential by default because HydraDB serialises writes per database; a higher
    ``concurrency`` only overlaps the Python side. Re-running the same list is safe: finished
    articles come back ``unchanged``, so an interrupted ingest resumes by running it again.
    A guard failure (read-only workspace, namespace mismatch) raises before anything is written.
    """
    check_target(graph, workspace, builtin_ingest=builtin_ingest)
    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    pairs = list(items)
    total = len(pairs)
    summary = WriteSummary()
    slots: list[WriteResult | WriteError | None] = [None] * total
    done = 0
    sem = asyncio.Semaphore(concurrency)
    started = time.perf_counter()

    async def one(i: int, article: Article, extraction: ArticleExtraction | None) -> None:
        nonlocal done
        async with sem:
            try:
                out: WriteResult | WriteError = await write_article(
                    graph, workspace, article, extraction, builtin_ingest=builtin_ingest
                )
            except Exception as exc:  # recorded, never swallowed silently
                out = WriteError(url=article.url, error=f"{type(exc).__name__}: {exc}")
            slots[i] = out
            done += 1
            if progress is not None:
                progress(done, total, out)

    await asyncio.gather(*(one(i, a, e) for i, (a, e) in enumerate(pairs)))
    for out in slots:
        if isinstance(out, WriteResult):
            summary.results.append(out)
        elif isinstance(out, WriteError):
            summary.errors.append(out)
    summary.seconds = time.perf_counter() - started
    return summary


def pair_extractions(
    articles: Sequence[Article], extractions: Sequence[ArticleExtraction]
) -> list[tuple[Article, ArticleExtraction | None]]:
    """Match extractions to articles by URL (articles without one get ``None``)."""
    by_url = {e.url: e for e in extractions}
    return [(a, by_url.get(a.url)) for a in articles]
