"""Gemini / Gemma adapter over the REST API (httpx)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

import httpx

from ..types import JsonSchema, LLMError, RawResult, RetryableError


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        *,
        api_key_env: str,
        base_url: str,
        env: Mapping[str, str] | None = None,
        client: httpx.Client | None = None,
        timeout: float = 120.0,
    ) -> None:
        self._api_key_env = api_key_env
        self._base_url = base_url.rstrip("/")
        self._env = env if env is not None else os.environ
        self._client = client or httpx.Client(timeout=timeout)

    def _key(self) -> str:
        key = self._env.get(self._api_key_env, "")
        if not key:
            raise LLMError(f"environment variable {self._api_key_env} is not set")
        return key

    def _scrub(self, text: str, key: str) -> str:
        return text.replace(key, "[redacted]")[:300]

    def build_body(
        self,
        prompt: str,
        max_tokens: int,
        temperature: float,
        json_schema: JsonSchema | None,
        thinking: dict[str, Any] | None,
    ) -> dict[str, Any]:
        gen: dict[str, Any] = {"maxOutputTokens": max_tokens, "temperature": temperature}
        if json_schema is not None:
            gen["responseMimeType"] = "application/json"
            gen["responseSchema"] = json_schema
        if thinking:
            gen["thinkingConfig"] = dict(thinking)
        return {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen,
        }

    def generate(
        self,
        model: str,
        prompt: str,
        max_tokens: int,
        temperature: float,
        json_schema: JsonSchema | None,
        thinking: dict[str, Any] | None,
    ) -> RawResult:
        key = self._key()
        url = f"{self._base_url}/models/{model}:generateContent"
        body = self.build_body(prompt, max_tokens, temperature, json_schema, thinking)
        try:
            resp = self._client.post(url, json=body, headers={"x-goog-api-key": key})
        except httpx.HTTPError as exc:
            raise LLMError(f"network error: {type(exc).__name__}") from None

        if resp.status_code in (429, 503):
            raise RetryableError(
                resp.status_code,
                f"{model} returned {resp.status_code}",
                retry_after=resp.headers.get("retry-after"),
            )
        if resp.status_code != 200:
            raise LLMError(f"{model} returned {resp.status_code}: {self._scrub(resp.text, key)}")
        try:
            data = resp.json()
            parts = data["candidates"][0]["content"].get("parts", [])
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            usage = data.get("usageMetadata", {})
            tokens_in = int(usage.get("promptTokenCount", 0))
            tokens_out = int(usage.get("candidatesTokenCount", 0)) + int(
                usage.get("thoughtsTokenCount", 0)
            )
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError(f"{model} returned an unexpected response shape") from None
        return RawResult(text=text, tokens_in=tokens_in, tokens_out=tokens_out)
