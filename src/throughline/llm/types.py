"""Shared types for the LLM client."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

JsonSchema = dict[str, Any]


class LLMError(Exception):
    """A call failed in a way the client will not retry. Messages never contain API keys."""


class RetryableError(LLMError):
    """HTTP 429 or 503 from a provider. `retry_after` is the raw Retry-After header, if any."""

    def __init__(self, status: int, message: str = "", retry_after: str | None = None) -> None:
        super().__init__(message or f"provider returned {status}")
        self.status = status
        self.retry_after = retry_after


@dataclass(frozen=True)
class Result:
    """Outcome of one `complete()` call.

    For a cache hit the token counts and seconds are those of the original call, and
    `cache_hit` is True so latency statistics can leave it out.
    """

    text: str
    tokens_in: int
    tokens_out: int
    seconds: float
    cache_hit: bool
    model: str
    provider: str
    status: str = "ok"
    calls: int = 1  # provider calls behind this result: 0 for a cache hit, 2 after a JSON repair


@dataclass(frozen=True)
class RawResult:
    """What a provider adapter returns for one successful call."""

    text: str
    tokens_in: int
    tokens_out: int
