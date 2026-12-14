from __future__ import annotations

import httpx
import pytest

from throughline.llm.config import DEFAULT_CONFIG_PATH, load_config
from throughline.llm.providers.gemini import GeminiProvider
from throughline.llm.types import LLMError, RetryableError


def provider_with(handler, env=None) -> GeminiProvider:
    return GeminiProvider(
        api_key_env="K",
        base_url="https://host/v1beta/",
        env={"K": "abc"} if env is None else env,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_request_shape_and_usage_mapping() -> None:
    captured = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["url"] = str(req.url)
        captured["key"] = req.headers.get("x-goog-api-key")
        captured["body"] = req.read()
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "hid", "thought": True}, {"text": "ans"}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 4,
                    "thoughtsTokenCount": 3,
                },
            },
        )

    schema = {"type": "object"}
    raw = provider_with(handler).generate(
        "gemma", "hi", 50, 0.0, schema, {"thinkingLevel": "minimal"}
    )
    assert (raw.text, raw.tokens_in, raw.tokens_out) == ("ans", 10, 7)
    assert captured["url"] == "https://host/v1beta/models/gemma:generateContent"
    assert "key" not in captured["url"] and captured["key"] == "abc"
    import json

    gen = json.loads(captured["body"])["generationConfig"]
    assert gen["responseMimeType"] == "application/json"
    assert gen["responseSchema"] == schema
    assert gen["thinkingConfig"] == {"thinkingLevel": "minimal"}
    assert gen["maxOutputTokens"] == 50


def test_no_json_or_thinking_keys_when_unused() -> None:
    body = provider_with(lambda r: httpx.Response(500)).build_body("p", 5, 0.0, None, None)
    assert set(body["generationConfig"]) == {"maxOutputTokens", "temperature"}


@pytest.mark.parametrize("status", [429, 503])
def test_retryable_statuses(status: int) -> None:
    prov = provider_with(lambda r: httpx.Response(status, headers={"Retry-After": "9"}))
    with pytest.raises(RetryableError) as exc:
        prov.generate("m", "p", 5, 0.0, None, None)
    assert exc.value.status == status and exc.value.retry_after == "9"


def test_other_errors_and_missing_key() -> None:
    with pytest.raises(LLMError) as exc:
        provider_with(lambda r: httpx.Response(400, text="oops abc")).generate(
            "m", "p", 5, 0.0, None, None
        )
    assert "abc" not in str(exc.value) and not isinstance(exc.value, RetryableError)
    with pytest.raises(LLMError, match="K is not set"):
        provider_with(lambda r: httpx.Response(200), env={}).generate("m", "p", 5, 0.0, None, None)


def test_repo_config_parses() -> None:
    cfg = load_config(DEFAULT_CONFIG_PATH)
    # D-047: eval is pinned to 3.1 Flash-Lite, product answers try the Flash-Lite chain first
    assert cfg.pinned_model == "gemini-3.1-flash-lite"
    assert cfg.chain("answer") == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemma-4-31b-it",
    ]
    pinned = cfg.model(cfg.pinned_model)
    assert (pinned.rpm, pinned.tpm, pinned.rpd) == (15, 250000, 500) and pinned.thinking is None
    assert cfg.chain("extraction")[0] == "gemini-3.5-flash-lite"
    gemma = cfg.model("gemma-4-31b-it")
    assert (gemma.rpm, gemma.tpm, gemma.rpd) == (30, 16000, 14400)
    assert gemma.thinking == {"thinkingLevel": "minimal"}
    assert cfg.model("gemini-3.5-flash-lite").thinking is None
    assert cfg.providers["gemini"].api_key_env == "GEMINI_API_KEY"
    assert cfg.providers["gemini"].daily_reset_tz == "America/Los_Angeles"
    assert all(m in cfg.models for chain in cfg.roles.values() for m in chain)


def test_eval_purposes_resolve_to_the_pinned_flash_lite_and_asks_to_the_fast_chain() -> None:
    from throughline.llm.client import LLMClient

    cfg = load_config(DEFAULT_CONFIG_PATH)
    client = LLMClient(cfg, cache=None, limiter=None, ledger=None, providers={})  # type: ignore[arg-type]
    assert client._chain("eval_graph", None, "answer") == ["gemini-3.1-flash-lite"]
    assert client._chain("ask", None, "answer")[0] == "gemini-3.5-flash-lite"
    with pytest.raises(ValueError):
        client._chain("eval_graph", "gemma-4-31b-it", "answer")
