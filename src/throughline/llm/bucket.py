"""Per-model rate limiter: RPM and TPM sliding windows plus a persisted per-day RPD counter.

The clock and sleeper are injectable (`clock` returns epoch seconds). A single lock guards all
state, but sleeping happens outside the lock so other threads are not blocked while one waits.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import LLMConfig

WINDOW = 60.0


def estimate_tokens(text: str) -> int:
    """Cheap input-token estimate: one token per 4 characters (rounded up, at least 1)."""
    return max(1, math.ceil(len(text) / 4))


def parse_retry_after(value: str | None, now: float) -> float | None:
    """Retry-After as seconds ("30") or an HTTP date. Returns seconds to wait, or None."""
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, when.timestamp() - now)


class DailyQuotaExhausted(Exception):
    """The model's requests-per-day budget is used up until `reset_in` seconds from now."""

    def __init__(self, model: str, reset_in: float) -> None:
        super().__init__(f"daily quota exhausted for {model}")
        self.model = model
        self.reset_in = reset_in


@dataclass
class Reservation:
    model: str
    ts: float
    tokens: int


class RateLimiter:
    def __init__(
        self,
        config: LLMConfig,
        *,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
        state_path: Path | str | None = None,
    ) -> None:
        self._config = config
        self._clock = clock
        self._sleep = sleeper
        self._state_path = Path(state_path) if state_path else None
        self._lock = threading.Lock()
        self._window: dict[str, deque[Reservation]] = {}
        self._paused_until: dict[str, float] = {}
        self._days: dict[str, dict[str, int | str]] = self._load_state()

    # --- daily counter -------------------------------------------------------------------
    def _tz(self, model: str) -> ZoneInfo:
        provider = self._config.model(model).provider
        return ZoneInfo(self._config.providers[provider].daily_reset_tz)

    def _day_key(self, model: str, now: float) -> str:
        return datetime.fromtimestamp(now, self._tz(model)).date().isoformat()

    def seconds_until_reset(self, model: str) -> float:
        """Seconds until the next local midnight in the provider's reset timezone."""
        now = self._clock()
        tz = self._tz(model)
        today = datetime.fromtimestamp(now, tz).date()
        # Build the next local midnight directly so DST shifts cannot skew it.
        midnight = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=tz)
        return max(0.0, midnight.timestamp() - now)

    def used_today(self, model: str) -> int:
        with self._lock:
            return self._count_today(model, self._clock())

    def _count_today(self, model: str, now: float) -> int:
        rec = self._days.get(model)
        if rec and rec["day"] == self._day_key(model, now):
            return int(rec["count"])
        return 0

    def _bump_today(self, model: str, now: float) -> None:
        day = self._day_key(model, now)
        rec = self._days.get(model)
        if not rec or rec["day"] != day:
            rec = {"day": day, "count": 0}
        rec["count"] = int(rec["count"]) + 1
        self._days[model] = rec
        self._save_state()

    def _load_state(self) -> dict[str, dict[str, int | str]]:
        if not self._state_path:
            return {}
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
            return {k: {"day": str(v["day"]), "count": int(v["count"])} for k, v in data.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def _save_state(self) -> None:
        if not self._state_path:
            return
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_name(f"{self._state_path.name}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(self._days), encoding="utf-8")
        os.replace(tmp, self._state_path)

    def usage(self, model: str) -> dict[str, int]:
        """Read-only view of the counters for the quota meter: requests and tokens in the last
        minute and requests today. Changes no state."""
        with self._lock:
            now = self._clock()
            win = [r for r in self._window.get(model, ()) if r.ts > now - WINDOW]
            return {
                "rpm_used": len(win),
                "tpm_used": sum(r.tokens for r in win),
                "rpd_used": self._count_today(model, now),
            }

    def reset_epoch(self, model: str) -> float:
        """Epoch seconds of the next daily reset (midnight in the provider's timezone)."""
        return self._clock() + self.seconds_until_reset(model)

    # --- pausing -------------------------------------------------------------------------
    def pause(self, model: str, seconds: float) -> None:
        """Hold every caller of `model` for `seconds` (used for Retry-After and backoff)."""
        with self._lock:
            until = self._clock() + max(0.0, seconds)
            self._paused_until[model] = max(self._paused_until.get(model, 0.0), until)

    # --- acquire / settle ----------------------------------------------------------------
    def _wait_needed(self, model: str, tokens: int, now: float) -> float:
        cfg = self._config.model(model)
        win = self._window.setdefault(model, deque())
        while win and win[0].ts <= now - WINDOW:
            win.popleft()
        wait = max(0.0, self._paused_until.get(model, 0.0) - now)
        if len(win) >= cfg.rpm:
            wait = max(wait, win[0].ts + WINDOW - now)
        budget = cfg.tpm - min(tokens, cfg.tpm)
        used = sum(r.tokens for r in win)
        if used > budget:
            for r in win:
                used -= r.tokens
                if used <= budget:
                    wait = max(wait, r.ts + WINDOW - now)
                    break
        return wait

    def acquire(self, model: str, est_tokens: int) -> tuple[Reservation, float]:
        """Block until a call is allowed. Returns the reservation and total seconds slept.

        Raises DailyQuotaExhausted instead of sleeping when the RPD budget is spent.
        """
        waited = 0.0
        while True:
            with self._lock:
                now = self._clock()
                cfg = self._config.model(model)
                if self._count_today(model, now) >= cfg.rpd:
                    raise DailyQuotaExhausted(model, self.seconds_until_reset(model))
                wait = self._wait_needed(model, est_tokens, now)
                if wait <= 0:
                    res = Reservation(model, now, est_tokens)
                    self._window[model].append(res)
                    self._bump_today(model, now)
                    return res, waited
            self._sleep(wait)
            waited += wait

    def settle(self, reservation: Reservation, actual_tokens: int) -> None:
        """Replace the input-token estimate with the real count once the call returned."""
        with self._lock:
            reservation.tokens = actual_tokens
