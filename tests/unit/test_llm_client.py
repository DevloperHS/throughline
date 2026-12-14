from __future__ import annotations

import json
import logging

import pytest
from test_llm_support import SENTINEL_KEY, make_client, make_config

from throughline.llm.client import ClientSettings, LLMClient
from throughline.llm.providers.fake import FakeProvider, rate_limited, unavailable
from throughline.llm.types import LLMError, RawResult

SCHEMA = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer"}}}


def test_429_then_success_is_recorded_with_wait(tmp_path) -> None:
    provider = FakeProvider([rate_limited("7"), "fine"])
    client, ledger, clock = make_client(tmp_path, provider)
    res = client.complete("p", purpose="ask", max_tokens=5)
    assert res.text == "fine" and res.model == "m1"
    statuses = [(e.status, e.wait_seconds) for e in ledger.entries()]
    assert statuses[0] == ("429", 7.0)
    assert statuses[1][0] == "ok"
    assert clock.sleeps == [7.0]


def test_backoff_without_retry_after_doubles(tmp_path) -> None:
    provider = FakeProvider([unavailable(), unavailable(), "fine"])
    client, ledger, clock = make_client(tmp_path, provider)
    client.complete("p", purpose="ask", max_tokens=5)
    assert clock.sleeps == [2.0, 4.0]
    assert [e.status for e in ledger.entries()] == ["503", "503", "ok"]


def test_http_date_retry_after(tmp_path) -> None:
    clock_start = 1_700_000_000.0  # 2023-11-14 22:13:20 UTC
    provider = FakeProvider([rate_limited("Tue, 14 Nov 2023 22:13:50 GMT"), "x"])
    client, _, clock = make_client(tmp_path, provider)
    assert clock.now == clock_start
    client.complete("p", purpose="ask", max_tokens=5)
    assert clock.sleeps == [30.0]


def test_non_eval_falls_back_after_repeated_failures(tmp_path) -> None:
    def respond(call):
        return unavailable() if call.model == "m1" else "from m2"

    provider = FakeProvider(responder=respond)
    client, ledger, _ = make_client(tmp_path, provider, settings=ClientSettings(max_attempts=2))
    res = client.complete("p", purpose="ask", max_tokens=5)
    assert res.model == "m2" and res.text == "from m2"
    assert [c.model for c in provider.calls] == ["m1", "m1", "m2"]
    assert [e.model for e in ledger.entries() if e.status == "ok"] == ["m2"]


def test_fallback_on_exhausted_daily_quota(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider, config=make_config(m1={"rpd": 0}))
    assert client.complete("p", purpose="ask", max_tokens=5).model == "m2"
    assert [c.model for c in provider.calls] == ["m2"]


def test_role_selects_chain(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider)
    assert client.complete("p", purpose="x", max_tokens=5, role="extraction").model == "m2"
    assert client.complete("p", purpose="x", max_tokens=5, model="m2").model == "m2"
    with pytest.raises(ValueError):
        client.complete("p", purpose="x", max_tokens=5, role="nope")
    with pytest.raises(ValueError):
        client.complete("p", purpose="x", max_tokens=5, model="unknown")


def test_all_models_failing_raises(tmp_path) -> None:
    provider = FakeProvider(responder=lambda c: unavailable())
    client, _, _ = make_client(tmp_path, provider, settings=ClientSettings(max_attempts=1))
    with pytest.raises(LLMError):
        client.complete("p", purpose="ask", max_tokens=5)


def test_eval_never_falls_back_and_waits(tmp_path) -> None:
    provider = FakeProvider([rate_limited("5")] * 6 + ["finally"])
    client, ledger, clock = make_client(
        tmp_path,
        provider,
        config=make_config(pin={"rpm": 100}),
        settings=ClientSettings(max_attempts=2),
    )
    res = client.complete("p", purpose="eval-graph", max_tokens=5)
    assert res.text == "finally" and res.model == "pin"
    assert {c.model for c in provider.calls} == {"pin"}
    assert clock.sleeps == [5.0] * 6
    assert [e.status for e in ledger.entries()].count("429") == 6


def test_eval_gives_up_after_max_wait(tmp_path) -> None:
    provider = FakeProvider(responder=lambda c: rate_limited("100"))
    client, _, _ = make_client(tmp_path, provider, settings=ClientSettings(eval_max_wait=250.0))
    with pytest.raises(LLMError):
        client.complete("p", purpose="eval", max_tokens=5)
    assert {c.model for c in provider.calls} == {"pin"}


def test_eval_rejects_non_pinned_model(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider)
    with pytest.raises(ValueError):
        client.complete("p", purpose="eval-x", model="m1", max_tokens=5)
    assert client.complete("p", purpose="eval-x", model="pin", max_tokens=5).model == "pin"
    assert len(provider.calls) == 1


def test_eval_waits_for_daily_reset(tmp_path) -> None:
    provider = FakeProvider()
    client, _, clock = make_client(
        tmp_path,
        provider,
        config=make_config(pin={"rpd": 1}),
        settings=ClientSettings(eval_max_wait=10**6),
    )
    client.complete("a", purpose="eval", max_tokens=5)
    client.complete("b", purpose="eval", max_tokens=5)
    assert len(clock.sleeps) == 1 and clock.sleeps[0] > 0
    assert len(provider.calls) == 2


def test_json_repair_is_a_second_counted_call(tmp_path) -> None:
    provider = FakeProvider(["not json", RawResult('{"a": 1}', 8, 3)])
    client, ledger, _ = make_client(tmp_path, provider)
    res = client.complete("p", purpose="ask", max_tokens=5, json_schema=SCHEMA)
    assert json.loads(res.text) == {"a": 1}
    assert len(provider.calls) == 2
    assert "valid JSON" in provider.calls[1].prompt and provider.calls[1].prompt.startswith("p")
    assert [e.status for e in ledger.entries()] == ["ok", "ok"]
    assert provider.calls[0].json_schema == SCHEMA
    # the repaired result is cached under the original prompt
    again = client.complete("p", purpose="ask", max_tokens=5, json_schema=SCHEMA)
    assert again.cache_hit and len(provider.calls) == 2


def test_json_second_failure_raises_and_is_not_cached(tmp_path) -> None:
    provider = FakeProvider(["nope", '{"a": "str"}'])
    client, ledger, _ = make_client(tmp_path, provider)
    with pytest.raises(LLMError):
        client.complete("p", purpose="ask", max_tokens=5, json_schema=SCHEMA)
    assert len(provider.calls) == 2 and len(ledger.entries()) == 2
    assert not (tmp_path / ".cache" / "llm").exists()


def test_json_fenced_reply_is_accepted(tmp_path) -> None:
    provider = FakeProvider(['```json\n{"a": 2}\n```'])
    client, _, _ = make_client(tmp_path, provider)
    res = client.complete("p", purpose="ask", max_tokens=5, json_schema=SCHEMA)
    assert json.loads(res.text) == {"a": 2} and len(provider.calls) == 1


def test_thinking_config_is_passed_and_changes_key(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider)
    client.complete("p", purpose="x", max_tokens=5, model="m1")
    client.complete("p", purpose="x", max_tokens=5, model="m2")
    assert provider.calls[0].thinking == {"thinkingLevel": "x"}
    assert provider.calls[1].thinking is None


def test_other_error_is_recorded_and_raised(tmp_path) -> None:
    provider = FakeProvider([LLMError("bad request")])
    client, ledger, _ = make_client(tmp_path, provider)
    with pytest.raises(LLMError):
        client.complete("p", purpose="ask", max_tokens=5)
    assert [e.status for e in ledger.entries()] == ["error"]


def test_real_token_counts_and_seconds(tmp_path) -> None:
    from test_llm_support import FakeClock

    clock = FakeClock()
    provider = FakeProvider([RawResult("t", 123, 45)], delay=3.0, sleeper=clock.sleep)
    client, ledger, _ = make_client(tmp_path, provider, clock=clock)
    res = client.complete("p", purpose="ask", max_tokens=5)
    assert (res.tokens_in, res.tokens_out, res.seconds) == (123, 45, 3.0)
    assert ledger.entries()[0].seconds == 3.0


def test_api_key_never_leaks(tmp_path, caplog) -> None:
    import httpx

    from throughline.llm.providers.gemini import GeminiProvider

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(400, text=f"bad key {SENTINEL_KEY}")

    provider = GeminiProvider(
        api_key_env="KEY_ENV",
        base_url="http://example.invalid/v1beta",
        env={"KEY_ENV": SENTINEL_KEY},
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    client, ledger, _ = make_client(tmp_path, provider)
    with caplog.at_level(logging.DEBUG), pytest.raises(LLMError) as exc:
        client.complete("p", purpose="ask", max_tokens=5)
    assert SENTINEL_KEY not in str(exc.value)
    assert SENTINEL_KEY not in repr(ledger.entries())
    assert SENTINEL_KEY not in caplog.text
    assert all(SENTINEL_KEY not in str(r.url) for r in seen)
    assert seen[0].headers["x-goog-api-key"] == SENTINEL_KEY
    (tmp_path / "x").mkdir()
    assert all(SENTINEL_KEY not in p.read_text() for p in tmp_path.rglob("*.json"))


def test_default_wrapper_uses_installed_client(tmp_path) -> None:
    from throughline.llm import client as mod

    inst: LLMClient = make_client(tmp_path, FakeProvider(["via wrapper"]))[0]
    mod.set_default_client(inst)
    try:
        assert mod.complete("p", purpose="x", max_tokens=5).text == "via wrapper"
    finally:
        mod.set_default_client(None)
