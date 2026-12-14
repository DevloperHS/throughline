"""Shared helpers for the LLM tests (no tests here)."""

from __future__ import annotations

from pathlib import Path

from throughline.llm.bucket import RateLimiter
from throughline.llm.cache import DiskCache
from throughline.llm.client import ClientSettings, LLMClient
from throughline.llm.config import LLMConfig, ModelConfig, ProviderConfig
from throughline.llm.ledger import MemoryLedger

SENTINEL_KEY = "sentinel-key-0123456789"


class FakeClock:
    """Epoch-seconds clock whose sleeper just moves time forward."""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_config(**overrides: dict) -> LLMConfig:
    models = {
        "m1": ModelConfig(
            "m1", "gemini", rpm=5, tpm=1000, rpd=100, thinking={"thinkingLevel": "x"}
        ),
        "m2": ModelConfig("m2", "gemini", rpm=5, tpm=1000, rpd=100),
        "pin": ModelConfig("pin", "gemini", rpm=5, tpm=1000, rpd=100),
    }
    for name, kw in overrides.items():
        base = models[name]
        models[name] = ModelConfig(**{**base.__dict__, **kw})
    return LLMConfig(
        providers={"gemini": ProviderConfig("gemini", "KEY_ENV", "http://example.invalid")},
        models=models,
        roles={"answer": ["m1", "m2"], "extraction": ["m2"]},
        pinned_model="pin",
    )


def make_client(
    tmp_path: Path,
    provider,
    clock: FakeClock | None = None,
    config: LLMConfig | None = None,
    settings: ClientSettings | None = None,
) -> tuple[LLMClient, MemoryLedger, FakeClock]:
    clock = clock or FakeClock()
    config = config or make_config()
    ledger = MemoryLedger()
    client = LLMClient(
        config,
        cache=DiskCache(tmp_path / "cache" / "eval", tmp_path / ".cache" / "llm"),
        limiter=RateLimiter(config, clock=clock, sleeper=clock.sleep),
        ledger=ledger,
        providers={"gemini": provider},
        settings=settings,
        clock=clock,
        sleeper=clock.sleep,
        jitter=lambda: 0.0,
    )
    return client, ledger, clock
