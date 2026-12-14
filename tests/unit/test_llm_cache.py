from __future__ import annotations

import pytest
from test_llm_support import make_client

from throughline.llm.cache import CacheEntry, DiskCache, cache_key
from throughline.llm.providers.fake import FakeProvider
from throughline.llm.types import RawResult

BASE = {"max_tokens": 10, "temperature": 0.0, "json_schema": None, "thinking": None}


def test_key_is_stable_and_order_independent() -> None:
    a = cache_key("gemini", "m", "hi", {"a": 1, "b": 2})
    b = cache_key("gemini", "m", "hi", {"b": 2, "a": 1})
    assert a == b and len(a) == 64


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "other"},
        {"model": "m2"},
        {"prompt": "hi!"},
        {"params": {**BASE, "max_tokens": 11}},
        {"params": {**BASE, "temperature": 0.5}},
        {"params": {**BASE, "json_schema": {"type": "object"}}},
        {"params": {**BASE, "thinking": {"thinkingLevel": "minimal"}}},
    ],
)
def test_key_sensitive_to_every_param(change: dict) -> None:
    args = {"provider": "gemini", "model": "m", "prompt": "hi", "params": BASE, **change}
    assert cache_key(**args) != cache_key("gemini", "m", "hi", BASE)


def test_roots_by_purpose(tmp_path) -> None:
    cache = DiskCache(tmp_path / "e", tmp_path / "o")
    entry = CacheEntry("t", 1, 2, 0.5, "m", "gemini")
    p_eval = cache.put("eval-answer", "k", entry)
    p_other = cache.put("extract", "k", entry)
    assert p_eval.parent == tmp_path / "e"
    assert p_other.parent == tmp_path / "o"
    assert cache.get("eval", "k") == entry
    assert not list((tmp_path / "e").glob("*.tmp"))


def test_corrupt_entry_is_a_miss(tmp_path) -> None:
    cache = DiskCache(tmp_path / "e", tmp_path / "o")
    cache.put("x", "k", CacheEntry("t", 1, 2, 0.5, "m", "gemini"))
    cache.path_for("x", "k").write_text("{not json", encoding="utf-8")
    assert cache.get("x", "k") is None


def test_second_identical_call_is_cache_hit_with_no_provider_call(tmp_path) -> None:
    provider = FakeProvider([RawResult("hello", 11, 7)])
    client, ledger, _ = make_client(tmp_path, provider)
    first = client.complete("p", purpose="ask", max_tokens=5)
    second = client.complete("p", purpose="ask", max_tokens=5)
    assert not first.cache_hit and second.cache_hit
    assert len(provider.calls) == 1
    assert (second.tokens_in, second.tokens_out, second.text) == (11, 7, "hello")
    assert [e.cache_hit for e in ledger.entries()] == [False, True]
    assert list((tmp_path / ".cache" / "llm").glob("*.json"))
    assert not (tmp_path / "cache" / "eval").exists()


def test_different_param_misses_cache(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider)
    client.complete("p", purpose="ask", max_tokens=5)
    client.complete("p", purpose="ask", max_tokens=6)
    assert len(provider.calls) == 2


def test_eval_purpose_writes_eval_root(tmp_path) -> None:
    client, _, _ = make_client(tmp_path, FakeProvider())
    client.complete("p", purpose="eval-graph", max_tokens=5)
    assert list((tmp_path / "cache" / "eval").glob("*.json"))
    assert not (tmp_path / ".cache" / "llm").exists()
