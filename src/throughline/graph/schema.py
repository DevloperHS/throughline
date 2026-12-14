"""The small fixed graph schema (SPEC section 5).

Entity ids are always built with ``selfgraph.entity_id(type, name)``; company-style suffixes are
dropped there (``Organization`` + ``Acme Corp`` -> ``organization:acme``).

Single-valued relations: a SelfGraph schema marks a relation as single-valued with
``max_count=1`` on one endpoint. With the graph opened in ``contradiction="supersede"`` mode
(see ``store.open_graph``) a newer fact retires the older one, which stays readable with
``as_of`` / ``known_at``.
"""

from __future__ import annotations

from typing import Any

from selfgraph import Schema

ENTITY_TYPES: tuple[str, ...] = (
    "Person",
    "Organization",
    "Product",
    "Place",
    "Law",
    "Event",
    "Other",
)

RELATION_TYPES: tuple[str, ...] = (
    "ACQUIRED",
    "INVESTED_IN",
    "PARTNERED_WITH",
    "SUED",
    "ANNOUNCED",
    "LAUNCHED",
    "REPORTED",
    "CEO_OF",
    "WORKS_AT",
    "LOCATED_IN",
    "SUPPLIES",
    "COMPETES_WITH",
    "REGULATED_BY",
    "RELATED_TO",
)

# relation type -> endpoint that is capped at one current relation.
# CEO_OF: an organization has one current CEO ("to" side). WORKS_AT: a person has one employer.
SINGLE_VALUED: dict[str, str] = {"CEO_OF": "to", "WORKS_AT": "from"}

# Retrieval-seed synonyms (SelfGraph `synonyms` map question words to a type).
_RELATION_SYNONYMS: dict[str, list[str]] = {
    "ACQUIRED": ["bought", "purchased", "took over"],
    "INVESTED_IN": ["funded", "backed"],
    "PARTNERED_WITH": ["partnership", "teamed up with"],
    "SUED": ["lawsuit", "took legal action"],
    "CEO_OF": ["chief executive", "runs", "leads"],
    "WORKS_AT": ["employer", "employed by"],
    "REGULATED_BY": ["regulator", "overseen by"],
    "COMPETES_WITH": ["rival", "competitor"],
}
_ENTITY_SYNONYMS: dict[str, list[str]] = {
    "Organization": ["company", "firm", "corporation", "business"],
    "Person": ["executive", "founder"],
    "Place": ["city", "country", "region"],
    "Law": ["regulation", "act", "bill"],
}


def schema_dict() -> dict[str, Any]:
    """The schema as a plain dict (the wire format with a ``from`` key)."""
    relations: list[dict[str, Any]] = []
    for rel in RELATION_TYPES:
        item: dict[str, Any] = {"type": rel, "synonyms": _RELATION_SYNONYMS.get(rel, [])}
        side = SINGLE_VALUED.get(rel)
        if side:
            item[side] = {"max_count": 1}
        relations.append(item)
    return {
        "name": "throughline-news",
        "entities": [{"name": n, "synonyms": _ENTITY_SYNONYMS.get(n, [])} for n in ENTITY_TYPES],
        "relations": relations,
    }


def build_schema() -> Schema:
    """The SelfGraph ``Schema`` object bound to every workspace namespace."""
    return Schema.model_validate(schema_dict())
