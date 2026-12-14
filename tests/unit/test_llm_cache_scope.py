"""`cache_scope` and the built-in extraction purpose (D-029). Eval behaviour must not change."""

from __future__ import annotations

import pytest
from test_llm_support import make_client

from throughline.llm.cache import resolve_scope
from throughline.llm.providers.fake import FakeProvider


def test_default_scope_follows_the_purpose() -> None:
    assert resolve_scope("eval-graph") == "committed"
    assert resolve_scope("user_extract") == "local"
    assert resolve_scope("builtin_extract") == "local"  # only an explicit scope commits it
    assert resolve_scope("builtin_extract", "committed") == "committed"


def test_invalid_scope_and_local_eval_are_rejected() -> None:
    with pytest.raises(ValueError):
        resolve_scope("x", "elsewhere")
    with pytest.raises(ValueError):
        resolve_scope("eval-graph", "local")


def test_eval_purpose_still_uses_pinned_model_and_committed_root(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider)
    client.complete("p", purpose="eval-graph", max_tokens=5, role="extraction")
    assert [c.model for c in provider.calls] == ["pin"]  # role ignored, no fallback
    assert list((tmp_path / "cache" / "eval").glob("*.json"))
    with pytest.raises(ValueError):
        client.complete("p", purpose="eval-graph", model="m1", max_tokens=5)
    with pytest.raises(ValueError):
        client.complete("p", purpose="eval-graph", max_tokens=5, cache_scope="local")


def test_builtin_extract_uses_extraction_chain_and_committed_root(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider)
    res = client.complete(
        "p", purpose="builtin_extract", role="extraction", max_tokens=5, cache_scope="committed"
    )
    assert res.model == "m2" and [c.model for c in provider.calls] == ["m2"]
    assert len(list((tmp_path / "cache" / "eval").glob("*.json"))) == 1
    assert not (tmp_path / ".cache" / "llm").exists()
    again = client.complete(
        "p", purpose="builtin_extract", role="extraction", max_tokens=5, cache_scope="committed"
    )
    assert again.cache_hit and again.calls == 0 and len(provider.calls) == 1


def test_user_extract_goes_to_the_local_cache(tmp_path) -> None:
    provider = FakeProvider()
    client, _, _ = make_client(tmp_path, provider)
    client.complete("p", purpose="user_extract", role="extraction", max_tokens=5)
    assert len(list((tmp_path / ".cache" / "llm").glob("*.json"))) == 1
    assert not (tmp_path / "cache" / "eval").exists()


def test_result_counts_provider_calls(tmp_path) -> None:
    schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer"}}}
    provider = FakeProvider(["nope", '{"a": 1}'])
    client, _, _ = make_client(tmp_path, provider)
    res = client.complete("p", purpose="ask", max_tokens=5, json_schema=schema)
    assert res.calls == 2
