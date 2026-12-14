from __future__ import annotations

import threading
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from test_llm_support import FakeClock, make_config

from throughline.llm.bucket import (
    DailyQuotaExhausted,
    RateLimiter,
    estimate_tokens,
    parse_retry_after,
)

LA = ZoneInfo("America/Los_Angeles")


def limiter(clock, tmp_path=None, **over):
    state = tmp_path / "state.json" if tmp_path else None
    return RateLimiter(make_config(**over), clock=clock, sleeper=clock.sleep, state_path=state)


def test_estimate_tokens() -> None:
    assert estimate_tokens("a" * 8) == 2
    assert estimate_tokens("") == 1


def test_rpm_enforced() -> None:
    clock = FakeClock()
    rl = limiter(clock, m1={"rpm": 2})
    rl.acquire("m1", 1)
    clock.now += 10
    rl.acquire("m1", 1)
    assert clock.sleeps == []
    _, waited = rl.acquire("m1", 1)
    assert clock.sleeps == [50.0] and waited == 50.0


def test_tpm_enforced_and_settle_corrects() -> None:
    clock = FakeClock()
    rl = limiter(clock, m1={"tpm": 1000})
    res, _ = rl.acquire("m1", 600)
    clock.now += 20
    rl.acquire("m1", 300)
    assert clock.sleeps == []
    rl.acquire("m1", 200)  # 600+300+200 > 1000: wait until the first call leaves the window
    assert clock.sleeps == [40.0]
    # real usage was smaller than the estimate, so the next call fits without waiting
    clock2 = FakeClock()
    rl2 = limiter(clock2, m1={"tpm": 1000})
    r, _ = rl2.acquire("m1", 900)
    rl2.settle(r, 100)
    rl2.acquire("m1", 800)
    assert clock2.sleeps == []


def test_oversized_request_does_not_deadlock() -> None:
    clock = FakeClock()
    rl = limiter(clock, m1={"tpm": 100})
    rl.acquire("m1", 5000)
    assert clock.sleeps == []


def test_rpd_exhausted_and_persisted(tmp_path) -> None:
    clock = FakeClock(datetime(2026, 12, 14, 12, 0, tzinfo=LA).timestamp())
    rl = limiter(clock, tmp_path, m1={"rpd": 2})
    rl.acquire("m1", 1)
    rl.acquire("m1", 1)
    with pytest.raises(DailyQuotaExhausted) as exc:
        rl.acquire("m1", 1)
    assert exc.value.reset_in == 12 * 3600
    again = limiter(clock, tmp_path, m1={"rpd": 2})  # restart keeps the counter
    assert again.used_today("m1") == 2
    with pytest.raises(DailyQuotaExhausted):
        again.acquire("m1", 1)


def test_rpd_resets_at_pacific_midnight(tmp_path) -> None:
    clock = FakeClock(datetime(2026, 12, 14, 23, 59, 30, tzinfo=LA).timestamp())
    rl = limiter(clock, tmp_path, m1={"rpd": 1})
    rl.acquire("m1", 1)
    with pytest.raises(DailyQuotaExhausted):
        rl.acquire("m1", 1)
    assert rl.seconds_until_reset("m1") == 30
    clock.now += 31
    rl.acquire("m1", 1)  # new Pacific day
    assert rl.used_today("m1") == 1


def test_reset_is_dst_safe() -> None:
    # 2027-03-14 is the spring-forward day in the US: that local day is 23 hours long.
    clock = FakeClock(datetime(2027, 3, 14, 0, 30, tzinfo=LA).timestamp())
    rl = limiter(clock)
    assert rl.seconds_until_reset("m1") == 22.5 * 3600
    # Fall back (2027-11-07): 25 hours long.
    clock.now = datetime(2027, 11, 7, 0, 30, tzinfo=LA).timestamp()
    assert rl.seconds_until_reset("m1") == 24.5 * 3600


def test_midnight_is_not_utc_midnight() -> None:
    # 2026-12-15 07:00 UTC is 23:00 Pacific on the 14th: still the same Pacific day.
    clock = FakeClock(datetime(2026, 12, 15, 7, 0, tzinfo=UTC).timestamp())
    assert limiter(clock).seconds_until_reset("m1") == 3600


def test_retry_after_forms() -> None:
    assert parse_retry_after("30", 0) == 30.0
    assert parse_retry_after(" 2.5 ", 0) == 2.5
    now = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC).timestamp()
    assert parse_retry_after("Mon, 14 Dec 2026 12:01:30 GMT", now) == 90.0
    assert parse_retry_after("Mon, 14 Dec 2026 11:00:00 GMT", now) == 0.0
    assert parse_retry_after("garbage", now) is None
    assert parse_retry_after(None, now) is None


def test_pause_makes_acquire_wait() -> None:
    clock = FakeClock()
    rl = limiter(clock)
    rl.pause("m1", 7)
    rl.acquire("m1", 1)
    assert clock.sleeps == [7.0]
    rl.acquire("m2", 1)  # other models are unaffected
    assert clock.sleeps == [7.0]


def test_thread_safety_smoke(tmp_path) -> None:
    clock = FakeClock()
    rl = limiter(clock, tmp_path, m1={"rpm": 1000, "tpm": 10**9, "rpd": 1000})
    errors: list[Exception] = []

    def work() -> None:
        try:
            for _ in range(25):
                r, _ = rl.acquire("m1", 10)
                rl.settle(r, 5)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert rl.used_today("m1") == 200
