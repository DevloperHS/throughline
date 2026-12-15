"""Per-request model clients for a public host (D-180 to D-184).

Three ways a request can reach a model, picked by ``ClientFactory`` and never by global state:

- the visitor's own key (header ``X-Gemini-Key``): a client built around that key only, with its
  own rate limiter and quota meter, both keyed by a hash of the key;
- the owner's optional demo key: charged against a daily cap shared by everybody and a smaller
  cap per (hashed) visitor address;
- neither: a replay client that answers only from the committed caches and refuses a live call
  with ``KeyRequired``.

Every client reads the shipped demo cache (``cache/demo``) before it would call a provider, so the
example questions cost nothing in any mode.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from throughline.hosting.keys import ip_hash, key_hash, new_salt
from throughline.ingest.quota import QuotaMeter
from throughline.llm.bucket import RateLimiter
from throughline.llm.cache import CacheEntry, DiskCache, resolve_scope
from throughline.llm.client import LLMClient
from throughline.llm.config import LLMConfig, ProviderConfig
from throughline.llm.ledger import LedgerEntry, MemoryLedger
from throughline.llm.providers.base import Provider
from throughline.llm.types import JsonSchema, LLMError, RawResult

ProviderFactory = Callable[[ProviderConfig, str], Provider]

KEY_REQUIRED_MESSAGE = (
    "This hosted copy has no model key of its own. Paste your own free Gemini key in the "
    "panel on the left to ask your own questions or add sources, or try one of the example "
    "questions: those replay stored answers and need no key."
)
DEMO_QUOTA_MESSAGE = (
    "The shared demo quota for today is used up. Paste your own free Gemini key in the panel on "
    "the left, or try the example questions, which are replayed from the cache. The quota "
    "resets at midnight Pacific time."
)


class KeyRequired(LLMError):
    """A live model call was needed and there is no key (replay mode)."""


class DemoQuotaReached(LLMError):
    """The owner's demo key has no calls left for this visitor or for everybody today."""

    def __init__(self, scope: str) -> None:
        super().__init__(f"demo quota reached ({scope})")
        self.scope = scope


# --- demo quota ---------------------------------------------------------------------------
class DemoQuota:
    """Daily cap on demo-key provider calls, overall and per hashed visitor address.

    In memory only. The day rolls over at midnight in ``tz`` (Pacific, like the provider).
    """

    def __init__(
        self,
        daily_cap: int = 30,
        ip_cap: int = 5,
        *,
        clock: Callable[[], float] = time.time,
        tz: str = "America/Los_Angeles",
    ) -> None:
        self.daily_cap = max(0, daily_cap)
        self.ip_cap = max(0, ip_cap)
        self._clock = clock
        self._tz = ZoneInfo(tz)
        self._lock = threading.Lock()
        self._day = ""
        self._total = 0
        self._per: dict[str, int] = defaultdict(int)

    def _roll(self) -> None:
        day = datetime.fromtimestamp(self._clock(), self._tz).date().isoformat()
        if day != self._day:
            self._day, self._total = day, 0
            self._per = defaultdict(int)

    def charge(self, visitor: str) -> None:
        """Count one provider call or raise ``DemoQuotaReached``."""
        with self._lock:
            self._roll()
            if self._total >= self.daily_cap:
                raise DemoQuotaReached("global")
            if self._per[visitor] >= self.ip_cap:
                raise DemoQuotaReached("visitor")
            self._total += 1
            self._per[visitor] += 1

    def remaining(self, visitor: str | None = None) -> int:
        with self._lock:
            self._roll()
            left = self.daily_cap - self._total
            if visitor is not None:
                left = min(left, self.ip_cap - self._per[visitor])
            return max(0, left)

    def status(self) -> dict[str, int]:
        with self._lock:
            self._roll()
            return {"used": self._total, "cap": self.daily_cap, "per_visitor_cap": self.ip_cap}


# --- cache, ledger ------------------------------------------------------------------------
class LayeredDiskCache(DiskCache):
    """Reads the writable cache first, then the shipped read-only roots. Writes only the first."""

    def __init__(
        self, eval_root: Path | str, other_root: Path | str, shipped: list[Path | str]
    ) -> None:
        super().__init__(eval_root, other_root)
        self.shipped = [Path(p) for p in shipped]

    def get(self, purpose: str, key: str, scope: str | None = None) -> CacheEntry | None:
        entry = super().get(purpose, key, scope)
        if entry is not None or resolve_scope(purpose, scope) == "committed":
            return entry
        for root in self.shipped:
            probe = DiskCache(root, root).get(purpose, key, "local")
            if probe is not None:
                return probe
        return None


class RingLedger(MemoryLedger):
    """In-memory ledger that keeps the newest ``limit`` entries (a public host runs for days)."""

    def __init__(self, limit: int = 5000) -> None:
        super().__init__()
        self._limit = limit

    def record(self, entry: LedgerEntry) -> None:
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self._limit:
                del self._entries[: len(self._entries) - self._limit]


# --- providers ----------------------------------------------------------------------------
class RefusingProvider:
    """Stands in for a provider when there is no key: any live call raises ``KeyRequired``."""

    name = "none"

    def generate(self, *args: Any, **kwargs: Any) -> RawResult:
        raise KeyRequired(KEY_REQUIRED_MESSAGE)


class ChargingProvider:
    """Charges the demo quota before each real provider call."""

    def __init__(self, inner: Provider, quota: DemoQuota, visitor: str) -> None:
        self._inner = inner
        self._quota = quota
        self._visitor = visitor
        self.name = getattr(inner, "name", "gemini")

    def generate(
        self,
        model: str,
        prompt: str,
        max_tokens: int,
        temperature: float,
        json_schema: JsonSchema | None,
        thinking: dict[str, Any] | None,
    ) -> RawResult:
        self._quota.charge(self._visitor)
        return self._inner.generate(model, prompt, max_tokens, temperature, json_schema, thinking)


# --- meters -------------------------------------------------------------------------------
class InMemoryMeter(QuotaMeter):
    """Extraction quota counted in memory (a visitor's own key has no shared database row)."""

    def __init__(self, client: Any, cap: int, *, pack_size: int = 3) -> None:
        super().__init__(None, client, cap, pack_size=pack_size)  # type: ignore[arg-type]
        self._used: dict[str, int] = {}

    def used(self) -> int:
        return self._used.get(self.day(), 0)

    def record(self, calls: int) -> None:
        if calls > 0:
            day = self.day()
            self._used = {day: self._used.get(day, 0) + int(calls)}


class ReplayMeter(InMemoryMeter):
    def blocked_by(self) -> str | None:
        return "no_model"


class DemoMeter(InMemoryMeter):
    """Blocks when the demo quota (overall or for this visitor) has nothing left."""

    def __init__(self, client: Any, quota: DemoQuota, visitor: str, *, pack_size: int = 3):
        super().__init__(client, quota.daily_cap, pack_size=pack_size)
        self._quota = quota
        self._visitor = visitor

    def used(self) -> int:
        return self._quota.status()["used"]

    def record(self, calls: int) -> None:  # the provider wrapper already charged the quota
        return None

    def remaining_requests(self) -> int:
        return self._quota.remaining(self._visitor)

    def blocked_by(self) -> str | None:
        return "demo_quota" if self._quota.remaining(self._visitor) < 1 else None


# --- factory ------------------------------------------------------------------------------
class ClientFactory:
    """Builds the client a request should use. Holds no keys, only hashes of them."""

    def __init__(
        self,
        config: LLMConfig,
        *,
        eval_root: Path | str,
        local_root: Path | str,
        shipped_roots: list[Path | str],
        provider_factory: ProviderFactory,
        demo_key: str | None = None,
        quota: DemoQuota | None = None,
        ledger: MemoryLedger | None = None,
        pack_size: int = 3,
        max_keys: int = 500,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self.cache = LayeredDiskCache(eval_root, local_root, shipped_roots)
        self.ledger = ledger or RingLedger()
        self.provider_factory = provider_factory
        self._demo_key = demo_key or None
        self.quota = quota or DemoQuota(clock=clock)
        self.pack_size = pack_size
        self._clock = clock
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._by_key: OrderedDict[str, LLMClient] = OrderedDict()
        self._salt = new_salt()
        self._demo_limiter = RateLimiter(config, clock=clock)
        self._replay: LLMClient | None = None

    # -- identity ---------------------------------------------------------------------
    @property
    def has_demo_key(self) -> bool:
        return self._demo_key is not None

    def visitor_id(self, ip: str) -> str:
        return ip_hash(ip, self._salt)

    @property
    def salt(self) -> bytes:
        return self._salt

    def _providers(self, key: str) -> dict[str, Provider]:
        return {name: self.provider_factory(p, key) for name, p in self.config.providers.items()}

    def _client(self, providers: Mapping[str, Provider], limiter: RateLimiter) -> LLMClient:
        return LLMClient(
            self.config,
            cache=self.cache,
            limiter=limiter,
            ledger=self.ledger,
            providers=providers,
            clock=self._clock,
        )

    # -- the three modes --------------------------------------------------------------
    def for_key(self, key: str) -> LLMClient:
        """The visitor's own client: own limiter and meter, found again by the key's hash."""
        h = key_hash(key)
        with self._lock:
            client = self._by_key.get(h)
            if client is not None:
                self._by_key.move_to_end(h)
                return client
            limiter = RateLimiter(self.config, clock=self._clock)
            client = self._client(self._providers(key), limiter)
            client.mode = "visitor_key"  # type: ignore[attr-defined]
            client.meter = InMemoryMeter(client, 300, pack_size=self.pack_size)  # type: ignore[attr-defined]
            self._by_key[h] = client
            while len(self._by_key) > self._max_keys:
                self._by_key.popitem(last=False)
            return client

    def for_demo(self, visitor: str) -> LLMClient:
        assert self._demo_key is not None
        providers = {
            n: ChargingProvider(p, self.quota, visitor)
            for n, p in self._providers(self._demo_key).items()
        }
        client = self._client(providers, self._demo_limiter)
        client.mode = "demo_key"  # type: ignore[attr-defined]
        client.meter = DemoMeter(client, self.quota, visitor, pack_size=self.pack_size)  # type: ignore[attr-defined]
        return client

    def replay(self) -> LLMClient:
        if self._replay is None:
            limiter = RateLimiter(self.config, clock=self._clock)
            providers = {n: RefusingProvider() for n in self.config.providers}
            client = self._client(providers, limiter)
            client.mode = "replay"  # type: ignore[attr-defined]
            client.meter = ReplayMeter(client, 0, pack_size=self.pack_size)  # type: ignore[attr-defined]
            self._replay = client
        return self._replay

    def default_mode(self) -> str:
        return "demo_key" if self.has_demo_key else "replay"


def gemini_provider_factory(http_client: Any | None = None) -> ProviderFactory:
    """A provider that reads exactly the key it was built with, never the environment."""
    from throughline.llm.providers.gemini import GeminiProvider

    def build(pcfg: ProviderConfig, key: str) -> Provider:
        return GeminiProvider(
            api_key_env=pcfg.api_key_env,
            base_url=pcfg.base_url,
            env={pcfg.api_key_env: key},
            client=http_client,
        )

    return build
