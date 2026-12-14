"""Write-side helpers: entity ids, batch splitting and the empty-filter guard.

HydraDB rejects write batches of 1,000 or more relations (HydraDB issue #1476) and a Bolt row
over 2 MiB. SelfGraph also splits internally at the store level; this helper keeps our own
payloads small and ordered: every entity is written before any relation that mentions it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from selfgraph import entity_id

MAX_RELATIONS_PER_BATCH = 999  # strictly below 1,000 (HydraDB #1476)
MAX_ENTITIES_PER_BATCH = 999
MAX_ROW_BYTES = 2 * 1024 * 1024 - 64 * 1024  # SelfGraph's own per-row cap on HydraDB
MAX_BATCH_BYTES = 1024 * 1024  # keep each payload well inside one message

_FACT_KEYS = {"entities", "relations"}


def make_entity_id(type_: str, name: str) -> str:
    """Build an entity id. Always use this, never hand-build ids: suffixes such as `Co` drop."""
    if not type_.strip() or not name.strip():
        raise ValueError("entity type and name must be non-empty")
    return entity_id(type_, name)


def _size(row: Mapping[str, Any]) -> int:
    return len(json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def _entity_key(row: Mapping[str, Any]) -> str:
    return str(row.get("id") or make_entity_id(str(row.get("type", "")), str(row.get("name", ""))))


def _batches(rows: list[dict[str, Any]], max_rows: int) -> Iterator[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    size = 0
    for row in rows:
        row_size = _size(row)
        if row_size > MAX_ROW_BYTES:
            raise ValueError(f"row is {row_size} bytes, over the {MAX_ROW_BYTES} byte row cap")
        if batch and (len(batch) >= max_rows or size + row_size > MAX_BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(row)
        size += row_size
    if batch:
        yield batch


def split_facts(
    facts: Mapping[str, Any],
    *,
    max_relations: int = MAX_RELATIONS_PER_BATCH,
    max_entities: int = MAX_ENTITIES_PER_BATCH,
) -> list[dict[str, Any]]:
    """Split an ``insert.facts`` payload into ordered batches.

    All entity-only batches come first, then relation-only batches, so a relation never reaches
    the store before its endpoints. Exact duplicate rows are dropped; nothing else is lost.
    """
    unknown = set(facts) - _FACT_KEYS
    if unknown:
        raise ValueError(f"unsupported fact keys: {sorted(unknown)}")
    if not 1 <= max_relations < 1000:
        raise ValueError("max_relations must be between 1 and 999")
    if not 1 <= max_entities < 1000:
        raise ValueError("max_entities must be between 1 and 999")

    entities: dict[str, dict[str, Any]] = {}
    for row in facts.get("entities", []):
        entities.setdefault(_entity_key(row), dict(row))
    relations: dict[str, dict[str, Any]] = {}
    for row in facts.get("relations", []):
        relations.setdefault(json.dumps(row, sort_keys=True, default=str), dict(row))

    out: list[dict[str, Any]] = [
        {"entities": b} for b in _batches(list(entities.values()), max_entities)
    ]
    out += [{"relations": b} for b in _batches(list(relations.values()), max_relations)]
    return out


def require_filters(**filters: Any) -> dict[str, Any]:
    """Reject an empty filter set (HydraDB issue #1478: an empty filter matches everything).

    Returns the filters with unset (None) values removed; raises ``ValueError`` when nothing is
    left or a value is a blank string or empty collection.
    """
    kept: dict[str, Any] = {}
    for key, value in filters.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            raise ValueError(f"filter {key!r} is blank")
        if isinstance(value, (list, tuple, set, dict)) and not value:
            raise ValueError(f"filter {key!r} is empty")
        kept[key] = value
    if not kept:
        raise ValueError("at least one non-empty filter is required")
    return kept
