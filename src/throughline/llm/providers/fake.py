"""Scripted fake provider for tests. Never touches the network."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..types import JsonSchema, LLMError, RawResult, RetryableError


@dataclass
class FakeCall:
    model: str
    prompt: str
    max_tokens: int
    temperature: float
    json_schema: JsonSchema | None
    thinking: dict[str, Any] | None


def rate_limited(retry_after: str | None = None) -> RetryableError:
    return RetryableError(429, "rate limited", retry_after=retry_after)


def unavailable(retry_after: str | None = None) -> RetryableError:
    return RetryableError(503, "high demand", retry_after=retry_after)


# A scripted item is a text, a RawResult, or an exception instance to raise.
Scripted = str | RawResult | Exception


class FakeProvider:
    """Plays queued responses in order, or calls `responder(call)` when given.

    When the queue is empty, `default` is returned. `delay` is slept per call via `sleeper`.
    """

    def __init__(
        self,
        responses: list[Scripted] | None = None,
        *,
        responder: Callable[[FakeCall], Scripted] | None = None,
        default: str = "ok",
        delay: float = 0.0,
        sleeper: Callable[[float], None] = time.sleep,
        name: str = "gemini",
    ) -> None:
        self.name = name
        self._queue: deque[Scripted] = deque(responses or [])
        self._responder = responder
        self._default = default
        self._delay = delay
        self._sleep = sleeper
        self.calls: list[FakeCall] = []

    def push(self, *items: Scripted) -> None:
        self._queue.extend(items)

    def generate(
        self,
        model: str,
        prompt: str,
        max_tokens: int,
        temperature: float,
        json_schema: JsonSchema | None,
        thinking: dict[str, Any] | None,
    ) -> RawResult:
        call = FakeCall(model, prompt, max_tokens, temperature, json_schema, thinking)
        self.calls.append(call)
        if self._delay:
            self._sleep(self._delay)
        if self._queue:
            item = self._queue.popleft()
        elif self._responder:
            item = self._responder(call)
        else:
            item = self._default
        if isinstance(item, Exception):
            raise item
        if isinstance(item, RawResult):
            return item
        if not isinstance(item, str):
            raise LLMError("fake provider got an unsupported scripted item")
        return RawResult(
            text=item,
            tokens_in=max(1, len(prompt) // 4),
            tokens_out=max(1, len(item) // 4),
        )
