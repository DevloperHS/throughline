from __future__ import annotations

import pytest

from throughline.llm.ledger import JsonlLedger, LedgerEntry, percentile, summarize


def entry(status="ok", cache_hit=False, seconds=1.0, tin=10, tout=5, wait=0.0) -> LedgerEntry:
    return LedgerEntry(0.0, "gemini", "m", cache_hit, tin, tout, seconds, "p", status, wait)


def test_percentile() -> None:
    assert percentile([], 50) is None
    assert percentile([4.0], 95) == 4.0
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([0, 10], 95) == 9.5


def test_summary_uses_uncached_ok_only() -> None:
    entries = [entry(seconds=s) for s in (1, 2, 3, 4, 5)]
    entries += [entry(cache_hit=True, seconds=0.0), entry(cache_hit=True, seconds=0.0)]
    entries += [entry(status="429", seconds=100.0, wait=5.0), entry(status="error", seconds=99.0)]
    s = summarize(entries)
    assert s["by_status"] == {"ok": 7, "429": 1, "error": 1}
    assert s["cache_hits"] == 2
    assert s["p50_seconds"] == 3
    assert s["p95_seconds"] == pytest.approx(4.8)
    assert s["tokens_in"] == 50 and s["tokens_out"] == 25
    assert s["cached_tokens"] == 30
    assert s["wait_seconds"] == 5.0


def test_empty_summary() -> None:
    s = summarize([])
    assert s["calls"] == 0 and s["p50_seconds"] is None


def test_jsonl_roundtrip(tmp_path) -> None:
    path = tmp_path / "sub" / "ledger.jsonl"
    led = JsonlLedger(path)
    led.record(entry())
    led.record(entry(status="503", wait=2.0))
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2
    reloaded = JsonlLedger(path)
    assert reloaded.entries() == led.entries()
