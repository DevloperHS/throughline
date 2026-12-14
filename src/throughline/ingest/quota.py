"""Quota meter for user ingestion (SPEC 12, issue #18).

Two limits apply to adding sources: the daily cap in ``config/ingest.toml`` (counted here, per
Pacific day, only for real ``user_extract`` provider calls) and the provider's own requests per
day for the extraction model (read from the rate limiter). Eval calls and cache hits never count
against the cap. The model used is the first model of the ``extraction`` role that is not the
eval-pinned model, and ingestion never falls back to the pinned model (D-007).
"""

from __future__ import annotations

import math
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from throughline.db.repo import Repo
from throughline.ingest.rules import check_rules_version

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = ROOT / "config" / "ingest.toml"
IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class IngestConfig:
    daily_extraction_cap: int = 300
    pack_size: int = 3
    fetch_concurrency: int = 4
    max_urls_per_request: int = 25
    min_paste_chars: int = 80
    rules_version: str = "v2"  # `[extraction] rules_version` in config/ingest.toml (D-140)


def load_ingest_config(path: Path | str | None = None) -> IngestConfig:
    p = Path(path) if path else DEFAULT_CONFIG
    try:
        with p.open("rb") as fh:
            raw = tomllib.load(fh)
    except OSError:
        return IngestConfig()
    known = IngestConfig.__dataclass_fields__
    values: dict[str, Any] = {
        k: int(v) for k, v in raw.items() if k in known and k != "rules_version"
    }
    extraction = raw.get("extraction")
    if isinstance(extraction, dict) and "rules_version" in extraction:
        values["rules_version"] = check_rules_version(str(extraction["rules_version"]))
    return IngestConfig(**values)


def extraction_model(client: Any) -> str | None:
    """First extraction-chain model that is not the eval-pinned one."""
    try:
        chain = client.config.chain("extraction")
        pinned = client.config.pinned_model
    except Exception:
        return None
    return next((m for m in chain if m != pinned), None)


class UserExtractClient:
    """Wraps the shared client so extraction uses one fixed model with no fallback chain."""

    def __init__(self, client: Any, model: str) -> None:
        self._client = client
        self.model = model

    def complete(self, prompt: str, **kwargs: Any) -> Any:
        kwargs.pop("model", None)
        return self._client.complete(prompt, model=self.model, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


class QuotaMeter:
    def __init__(
        self,
        repo: Repo,
        client: Any,
        cap: int,
        *,
        pack_size: int = 3,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.repo = repo
        self.client = client
        self.cap = max(0, cap)
        self.pack_size = max(1, pack_size)
        self._clock = clock

    # --- identity ------------------------------------------------------------------------
    @property
    def model(self) -> str | None:
        return extraction_model(self.client)

    def _tz(self) -> ZoneInfo:
        model = self.model
        try:
            provider = self.client.config.model(model).provider
            return ZoneInfo(self.client.config.providers[provider].daily_reset_tz)
        except Exception:
            return ZoneInfo("America/Los_Angeles")

    def day(self) -> str:
        return datetime.fromtimestamp(self._clock(), self._tz()).date().isoformat()

    # --- counters ------------------------------------------------------------------------
    def used(self) -> int:
        row = self.repo.get_quota_day(self.day())
        return int(row.calls_used) if row else 0

    def record(self, calls: int) -> None:
        if calls > 0:
            self.repo.add_quota_calls(self.day(), int(calls), self.cap)

    def provider_remaining(self) -> int:
        """Requests the extraction model has left today (provider limit minus the local count)."""
        model = self.model
        if model is None:
            return 0
        try:
            limit = self.client.config.model(model).rpd
            return max(0, limit - int(self.client.limiter.used_today(model)))
        except Exception:
            return 0

    def remaining_requests(self) -> int:
        return max(0, min(self.cap - self.used(), self.provider_remaining()))

    def can_extract(self) -> bool:
        return self.remaining_requests() >= 1

    def blocked_by(self) -> str | None:
        if self.model is None:
            return "no_model"
        if self.cap - self.used() < 1:
            return "daily_cap"
        if self.provider_remaining() < 1:
            return "provider_quota"
        return None

    # --- report --------------------------------------------------------------------------
    def reset_in_seconds(self) -> int:
        model = self.model
        try:
            return round(self.client.limiter.seconds_until_reset(model))
        except Exception:
            return 0

    def status(self, queued: int = 0) -> dict[str, Any]:
        used, remaining = self.used(), self.remaining_requests()
        reset_in = self.reset_in_seconds()
        reset_at = datetime.fromtimestamp(self._clock() + reset_in, UTC)
        models = []
        try:
            for name, cfg in self.client.config.models.items():
                u = self.client.limiter.usage(name)
                models.append(
                    {
                        "model": name,
                        "role": cfg.role,
                        "rpm": _limit(u["rpm_used"], cfg.rpm),
                        "tpm": _limit(u["tpm_used"], cfg.tpm),
                        "rpd": _limit(u["rpd_used"], cfg.rpd),
                        "eval_pinned": name == self.client.config.pinned_model,
                    }
                )
        except Exception:
            models = []
        return {
            # Contract keys (docs/api.md)
            "day": self.day(),
            "calls_used": used,
            "cap": self.cap,
            "reset_in_seconds": reset_in,
            "model": self.model,
            # Meter details
            "remaining": max(0, self.cap - used),
            "remaining_requests": remaining,
            "blocked_by": self.blocked_by(),
            "resets_at": reset_at.isoformat(timespec="seconds"),
            "resets_at_ist": reset_at.astimezone(IST).isoformat(timespec="seconds"),
            "articles_remaining": math.floor(remaining * self.pack_size),
            "pack_size": self.pack_size,
            "queued": queued,
            "models": models,
        }


def _limit(used: int, limit: int) -> dict[str, int]:
    return {"used": used, "limit": limit, "remaining": max(0, limit - used)}
