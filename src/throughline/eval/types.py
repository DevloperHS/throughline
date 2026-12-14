"""The uniform result both systems return."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

STATE_ANSWERED = "answered"
STATE_ABSTAIN = "abstain"
STATE_ERROR = "error"


@dataclass
class SystemAnswer:
    """One system's answer to one question.

    ``seconds_llm`` is the time of uncached provider calls only (0 on a full cache replay);
    ``seconds_wall`` is the whole ask, including retrieval. ``cache_hit`` is True only when every
    LLM call of the ask was a cache hit.
    """

    text: str = ""
    abstained: bool = False
    state: str = STATE_ANSWERED
    tokens_in: int = 0
    tokens_out: int = 0
    seconds_llm: float = 0.0
    seconds_wall: float = 0.0
    calls: int = 0
    cache_hit: bool = False
    evidence_urls: list[str] = field(default_factory=list)
    model: str = ""
    prompt_version: str = ""
    error: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class System(Protocol):
    name: str

    async def answer(self, question: str) -> SystemAnswer: ...
