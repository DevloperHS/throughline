"""Result types of the answer pipeline. ``Answer.to_dict`` matches SPEC 6.2's response shape."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

STATE_ANSWERED = "answered"
STATE_ABSTAIN = "abstain"
STATE_ERROR = "error"


@dataclass
class Source:
    n: int
    title: str
    outlet: str | None
    url: str | None
    published_at: str | None
    passage: str
    kind: str = "passage"  # passage | relation
    how: str = "source_ids"  # how the URL was attributed (graph/provenance.py)


@dataclass
class PathHop:
    from_entity: str
    relation: str
    date: str | None
    to_entity: str
    sources: list[int] = field(default_factory=list)
    reversed: bool = False  # the relation points the other way (walked against its direction)

    def to_dict(self) -> dict[str, Any]:
        return {
            "from": self.from_entity,
            "relation": self.relation,
            "date": self.date,
            "to": self.to_entity,
            "sources": list(self.sources),
            "reversed": self.reversed,
        }


@dataclass
class CitationCheck:
    passed: bool
    problems: list[dict[str, Any]] = field(default_factory=list)
    retried: bool = False
    checked: bool = True  # False when no check was needed (abstain) or it could not run


@dataclass
class Cost:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0  # wall time of the whole ask
    llm_seconds: float = 0.0  # time of uncached provider calls only
    cache_hit: bool = False
    spent_usd: float = 0.0
    list_price_usd: float | None = None
    model: str | None = None
    prompt_version: str | None = None


@dataclass
class Answer:
    question: str
    workspace_id: str
    as_of: str | None
    known_at: str | None
    generated_at: str
    state: str
    answer: str | None = None
    verdict: dict[str, str] = field(default_factory=lambda: {"kind": "abstain", "value": "abstain"})
    path: list[PathHop] = field(default_factory=list)
    path_truncated: bool = False
    path_all: list[PathHop] = field(default_factory=list)
    path_reason: str | None = None
    sources: list[Source] = field(default_factory=list)
    citation_check: CitationCheck = field(default_factory=lambda: CitationCheck(True, [], False))
    answerable_verdict: str | None = None
    abstain: dict[str, Any] | None = None
    cost: Cost = field(default_factory=Cost)
    evidence_hash: str | None = None
    evidence_urls: list[str] = field(default_factory=list)
    context: dict[str, int] = field(default_factory=dict)  # retrieved, usable, shown, est_tokens
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["path"] = [h.to_dict() for h in self.path]
        d["path_all"] = [h.to_dict() for h in self.path_all]
        return d
