"""Provider protocol."""

from __future__ import annotations

from typing import Any, Protocol

from ..types import JsonSchema, RawResult


class Provider(Protocol):
    name: str

    def generate(
        self,
        model: str,
        prompt: str,
        max_tokens: int,
        temperature: float,
        json_schema: JsonSchema | None,
        thinking: dict[str, Any] | None,
    ) -> RawResult:
        """One model call. Raise RetryableError for 429/503 and LLMError for anything else."""
        ...
