"""``changed_since_as_of`` (SPEC 6.3, issue #24): would asking now bring in different sources?

One extra retrieval (no model call): the evidence of the same question read without the as-of
cut is compared with the sources the as-of answer was built from. Cheap and honest about its
limit: it says the evidence changed, not that the verdict would.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from throughline.answer.catalog import SourceCatalog
from throughline.answer.config import AnswerConfig
from throughline.answer.pipeline import as_of_cutoff, build_items, trim_to_budget

MAX_NEWER = 5


def _on_or_before(published: datetime, cutoff: datetime) -> bool:
    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    return published <= cutoff


async def newer_sources(
    graph: Any, catalog: SourceCatalog, question: str, answer: Any, cfg: AnswerConfig
) -> list[dict[str, Any]]:
    """Sources published after the as-of date, found by a retrieval with no as-of cut, that the
    as-of answer did not use (best effort)."""
    options: dict[str, Any] = {
        "numbered": True,
        "k": cfg.k,
        "depth": cfg.depth,
        "budget_tokens": cfg.retrieval_budget_tokens,
    }
    if cfg.rerank:
        options["rerank"] = cfg.rerank
    retrieved = await graph.retrieve(question, **options)
    items, _ = build_items(list(retrieved.evidence or []), catalog, cfg.kinds, None)
    items = trim_to_budget(items, cfg.context_budget_tokens)
    used = set(answer.evidence_urls or [])
    cutoff = as_of_cutoff(answer.as_of)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        for url in item.urls:
            if url in used or url in seen:
                continue
            seen.add(url)
            meta = catalog.lookup(url)
            published = meta.published_at if meta else None
            if cutoff is not None and (published is None or _on_or_before(published, cutoff)):
                continue  # only articles published after the as-of date count as "since"
            out.append(
                {
                    "title": meta.title if meta else url,
                    "outlet": meta.outlet if meta else None,
                    "url": url,
                    "published_at": meta.published_at.isoformat()
                    if meta and meta.published_at
                    else None,
                }
            )
    return out


async def changed_since(
    graph: Any, catalog: SourceCatalog, question: str, answer: Any, cfg: AnswerConfig
) -> tuple[bool, list[dict[str, Any]]]:
    """``(changed, newer_sources[:5])``; changed is True when any source is new."""
    found = await newer_sources(graph, catalog, question, answer, cfg)
    return bool(found), found[:MAX_NEWER]
