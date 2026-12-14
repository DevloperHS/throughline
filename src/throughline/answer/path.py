"""Reasoning path of an answer, built only from the relations the answer's sources support.

The path is a shortest chain, over the *cited* relations, from an entity named in the question to
an entity named in the answer. Cited relations are the retrieved relation records whose number
the answer cites, plus those whose article is cited through one of its passages. Each hop carries
the source numbers (cited in the answer) that back it. Nothing is invented: when no chain can be
formed the path is empty and ``reason`` says why.

SelfGraph's ``find_path`` is deliberately not used here: it walks the whole graph, so it could
return a hop that no cited source supports. A local breadth-first search over the cited relations
is deterministic (ties broken by entity id, then relation id) and testable without a store.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from throughline.answer.types import PathHop

MAX_NODES = 8


@dataclass(frozen=True)
class PathRelation:
    """A cited relation: ids and names are already resolved by the caller."""

    id: str
    type: str
    from_id: str
    to_id: str
    from_name: str
    to_name: str
    event_time: datetime | date | str | None
    sources: tuple[int, ...]  # cited evidence numbers that back this relation


@dataclass
class PathResult:
    hops: list[PathHop]
    truncated: bool
    reason: str | None
    all_hops: list[PathHop]


def _mentions(text: str, name: str) -> bool:
    name = name.strip()
    if len(name) < 2:
        return False
    return re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", text.lower()) is not None


def _date_text(value: datetime | date | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def build_path(
    relations: Sequence[PathRelation],
    *,
    question: str,
    answer: str,
    max_nodes: int = MAX_NODES,
) -> PathResult:
    def empty(reason: str) -> PathResult:
        return PathResult([], False, reason, [])

    if not relations:
        return empty("the answer cites no relation that links entities")
    names: dict[str, str] = {}
    adj: dict[str, list[tuple[str, PathRelation, bool]]] = {}
    for r in sorted(relations, key=lambda r: r.id):
        names[r.from_id], names[r.to_id] = r.from_name, r.to_name
        adj.setdefault(r.from_id, []).append((r.to_id, r, False))
        adj.setdefault(r.to_id, []).append((r.from_id, r, True))
    for edges in adj.values():
        edges.sort(key=lambda e: (e[0], e[1].id))

    starts = sorted(i for i, n in names.items() if _mentions(question, n))
    if not starts:
        return empty("no entity of the question appears in the cited relations")
    named = sorted(i for i, n in names.items() if _mentions(answer, n))
    # Prefer an answer entity the question did not name; for "Does A meet B?" both are named in
    # both, and the path then links two of them.
    ends = [i for i in named if i not in starts] or named
    if not ends or (len(ends) == 1 and starts == ends):
        return empty("the answer names no entity beyond the question's in the cited relations")

    best: list[tuple[str, PathRelation, bool]] | None = None
    for s in starts:
        prev: dict[str, tuple[str, PathRelation, bool] | None] = {s: None}
        queue = deque([s])
        while queue:
            node = queue.popleft()
            for nxt, rel, rev in adj.get(node, []):
                if nxt not in prev:
                    prev[nxt] = (node, rel, rev)
                    queue.append(nxt)
        for e in ends:
            if e == s or e not in prev:
                continue
            chain: list[tuple[str, PathRelation, bool]] = []
            cur = e
            while prev[cur] is not None:
                node, rel, rev = prev[cur]  # type: ignore[misc]
                chain.append((node, rel, rev))
                cur = node
            chain.reverse()
            if best is None or len(chain) < len(best):
                best = chain
    if best is None:
        return empty("no chain of cited relations links the question's entities to the answer's")

    hops: list[PathHop] = []
    for from_id, rel, rev in best:
        to_id = rel.from_id if rev else rel.to_id
        hops.append(
            PathHop(
                from_entity=names[from_id],
                relation=rel.type,
                date=_date_text(rel.event_time),
                to_entity=names[to_id],
                sources=sorted(rel.sources),
                reversed=rev,
            )
        )
    truncated = len(hops) + 1 > max_nodes
    return PathResult(hops[: max_nodes - 1] if truncated else list(hops), truncated, None, hops)


def cited_numbers(answer: str) -> list[int]:
    """Numbers cited in the answer text: ``[2]``, ``[1, 3]`` and ``[1][3]`` all count."""
    out: list[int] = []
    for group in re.findall(r"\[\s*(\d+(?:\s*[,;]\s*\d+)*)\s*\]", answer or ""):
        out.extend(int(x) for x in re.findall(r"\d+", group))
    return sorted(set(out))
