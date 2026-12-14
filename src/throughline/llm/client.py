"""The one LLM client: cache, rate limiting, fallback chain, retries, ledger."""

from __future__ import annotations

import os
import random
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .bucket import DailyQuotaExhausted, RateLimiter, estimate_tokens, parse_retry_after
from .cache import CacheEntry, DiskCache, cache_key, is_eval_purpose, resolve_scope
from .config import LLMConfig, load_config
from .ledger import JsonlLedger, Ledger, LedgerEntry
from .providers.base import Provider
from .providers.gemini import GeminiProvider
from .schema import validate_json
from .types import JsonSchema, LLMError, RawResult, Result, RetryableError

REPAIR_SUFFIX = (
    "\n\nYour previous reply was not usable ({error}). "
    "Reply again with only valid JSON that matches the required schema."
)


@dataclass(frozen=True)
class ClientSettings:
    max_attempts: int = 4  # per model, non-eval
    backoff_base: float = 2.0
    backoff_cap: float = 60.0
    max_retry_wait: float = 120.0  # non-eval: a longer Retry-After falls to the next model
    eval_max_wait: float = 6 * 3600.0  # eval: total waiting allowed before giving up


class _ModelUnavailable(Exception):
    """The model cannot serve this call now (retries or daily quota exhausted)."""


def _default_jitter() -> float:
    return random.random() * 0.25


class LLMClient:
    def __init__(
        self,
        config: LLMConfig,
        *,
        cache: DiskCache,
        limiter: RateLimiter,
        ledger: Ledger,
        providers: Mapping[str, Provider],
        settings: ClientSettings | None = None,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = _default_jitter,
    ) -> None:
        self.config = config
        self.cache = cache
        self.limiter = limiter
        self.ledger = ledger
        self.providers = dict(providers)
        self.settings = settings or ClientSettings()
        self._clock = clock
        self._sleep = sleeper
        self._jitter = jitter

    # --- model selection -----------------------------------------------------------------
    def _chain(self, purpose: str, model: str | None, role: str | None) -> list[str]:
        if is_eval_purpose(purpose):
            pinned = self.config.pinned_model
            if model is not None and model != pinned:
                raise ValueError(f"eval purposes use the pinned model {pinned!r}, not {model!r}")
            return [pinned]
        if model is not None:
            self.config.model(model)  # ValueError if unknown
            return [model]
        return self.config.chain(role or "answer")

    def _params(self, model: str, max_tokens: int, temperature: float, schema: JsonSchema | None):
        return {
            "max_tokens": max_tokens,
            "temperature": temperature,
            "json_schema": schema,
            "thinking": self.config.model(model).thinking,
        }

    # --- public API ----------------------------------------------------------------------
    def complete(
        self,
        prompt: str,
        *,
        purpose: str,
        model: str | None = None,
        max_tokens: int,
        temperature: float = 0.0,
        json_schema: JsonSchema | None = None,
        role: str | None = None,
        cache_scope: str | None = None,
    ) -> Result:
        # `cache_scope` picks the cache root only ("committed" or "local"); the model rules
        # (pinned model, no fallback) still follow the purpose. `builtin_extract` uses the
        # extraction chain with the committed root (D-029).
        scope = resolve_scope(purpose, cache_scope)
        chain = self._chain(purpose, model, role)
        keys = {
            m: cache_key(
                self.config.model(m).provider,
                m,
                prompt,
                self._params(m, max_tokens, temperature, json_schema),
            )
            for m in chain
        }
        for m in chain:
            entry = self.cache.get(purpose, keys[m], scope)
            if entry is not None:
                result = Result(
                    text=entry.text,
                    tokens_in=entry.tokens_in,
                    tokens_out=entry.tokens_out,
                    seconds=entry.seconds,
                    cache_hit=True,
                    model=entry.model,
                    provider=entry.provider,
                    calls=0,
                )
                self._record(result, purpose, status="ok")
                return result

        failures: list[str] = []
        for m in chain:
            try:
                result = self._generate(
                    m, prompt, purpose, max_tokens, temperature, json_schema, keys[m], scope
                )
            except _ModelUnavailable as exc:
                failures.append(f"{m}: {exc}")
                continue
            return result
        raise LLMError("no model could serve the call (" + "; ".join(failures) + ")")

    # --- internals -----------------------------------------------------------------------
    def _record(
        self,
        result: Result | None,
        purpose: str,
        *,
        status: str,
        model: str = "",
        provider: str = "",
        seconds: float = 0.0,
        wait: float = 0.0,
        tokens_in: int = 0,
        tokens_out: int = 0,
    ) -> None:
        if result is not None:
            entry = LedgerEntry(
                ts=self._clock(),
                provider=result.provider,
                model=result.model,
                cache_hit=result.cache_hit,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                seconds=result.seconds,
                purpose=purpose,
                status=status,
                wait_seconds=wait,
            )
        else:
            entry = LedgerEntry(
                ts=self._clock(),
                provider=provider,
                model=model,
                cache_hit=False,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                seconds=seconds,
                purpose=purpose,
                status=status,
                wait_seconds=wait,
            )
        self.ledger.record(entry)

    def _backoff(self, attempt: int) -> float:
        s = self.settings
        base = min(s.backoff_cap, s.backoff_base * 2 ** (attempt - 1))
        return base * (1 + self._jitter())

    def _call_once(
        self,
        model: str,
        prompt: str,
        purpose: str,
        max_tokens: int,
        temperature: float,
        json_schema: JsonSchema | None,
    ) -> tuple[RawResult, float]:
        """One logical call with the retry policy. Returns the reply and its wall seconds."""
        cfg = self.config.model(model)
        provider = self.providers[cfg.provider]
        is_eval = is_eval_purpose(purpose)
        s = self.settings
        attempt = 0
        slept = 0.0
        while True:
            attempt += 1
            try:
                reservation, waited = self.limiter.acquire(model, estimate_tokens(prompt))
            except DailyQuotaExhausted as exc:
                if not is_eval:
                    raise _ModelUnavailable("daily quota exhausted") from None
                if slept + exc.reset_in > s.eval_max_wait:
                    raise LLMError(
                        f"daily quota exhausted for pinned model {model}; "
                        f"reset is {exc.reset_in:.0f}s away"
                    ) from None
                self._sleep(exc.reset_in)
                slept += exc.reset_in
                attempt -= 1
                continue
            slept += waited
            start = self._clock()
            try:
                raw = provider.generate(
                    model, prompt, max_tokens, temperature, json_schema, cfg.thinking
                )
            except RetryableError as exc:
                seconds = self._clock() - start
                wait = parse_retry_after(exc.retry_after, self._clock())
                if wait is None:
                    wait = self._backoff(attempt)
                self._record(
                    None,
                    purpose,
                    status=str(exc.status),
                    model=model,
                    provider=cfg.provider,
                    seconds=seconds,
                    wait=wait,
                )
                if is_eval:
                    if slept + wait > s.eval_max_wait:
                        raise LLMError(
                            f"pinned model {model} still limited after {slept:.0f}s of waiting"
                        ) from None
                else:
                    if attempt >= s.max_attempts or wait > s.max_retry_wait:
                        raise _ModelUnavailable(f"{exc.status} after {attempt} attempts") from None
                self.limiter.pause(model, wait)
                continue
            except LLMError:
                self._record(
                    None,
                    purpose,
                    status="error",
                    model=model,
                    provider=cfg.provider,
                    seconds=self._clock() - start,
                    wait=waited,
                )
                raise
            seconds = self._clock() - start
            self.limiter.settle(reservation, raw.tokens_in)
            self._record(
                None,
                purpose,
                status="ok",
                model=model,
                provider=cfg.provider,
                seconds=seconds,
                wait=waited,
                tokens_in=raw.tokens_in,
                tokens_out=raw.tokens_out,
            )
            return raw, seconds

    def _generate(
        self,
        model: str,
        prompt: str,
        purpose: str,
        max_tokens: int,
        temperature: float,
        json_schema: JsonSchema | None,
        key: str,
        scope: str | None = None,
    ) -> Result:
        provider_name = self.config.model(model).provider
        raw, seconds = self._call_once(model, prompt, purpose, max_tokens, temperature, json_schema)
        text, tokens_in, tokens_out = raw.text, raw.tokens_in, raw.tokens_out
        calls = 1
        if json_schema is not None:
            text, error = validate_json(text, json_schema)
            if error:
                repair = prompt + REPAIR_SUFFIX.format(error=error)
                raw2, seconds2 = self._call_once(
                    model, repair, purpose, max_tokens, temperature, json_schema
                )
                tokens_in += raw2.tokens_in
                tokens_out += raw2.tokens_out
                seconds += seconds2
                calls = 2
                text, error = validate_json(raw2.text, json_schema)
                if error:
                    raise LLMError(f"{model} returned invalid JSON twice ({error})")
        self.cache.put(
            purpose,
            key,
            CacheEntry(text, tokens_in, tokens_out, seconds, model, provider_name),
            scope,
        )
        # The ledger already holds one line per provider call; the Result sums them.
        return Result(
            text, tokens_in, tokens_out, seconds, False, model, provider_name, calls=calls
        )


# --- default client ----------------------------------------------------------------------
def _load_dotenv(path: Path) -> None:
    """Set variables from a .env file that are not already in the environment. Never logs."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        value = value.strip().strip("'\"")
        if value:
            os.environ.setdefault(name.strip(), value)


def build_default_client(config_path: Path | str | None = None) -> LLMClient:
    config = load_config(config_path)
    root = config.root
    _load_dotenv(root / ".env")
    providers: dict[str, Provider] = {
        name: GeminiProvider(api_key_env=p.api_key_env, base_url=p.base_url)
        for name, p in config.providers.items()
    }
    return LLMClient(
        config,
        cache=DiskCache(root / "cache" / "eval", root / ".cache" / "llm"),
        limiter=RateLimiter(config, state_path=root / ".cache" / "rate_state.json"),
        ledger=JsonlLedger(root / ".cache" / "ledger.jsonl"),
        providers=providers,
    )


_default: LLMClient | None = None
_default_lock = threading.Lock()


def get_default_client() -> LLMClient:
    global _default
    with _default_lock:
        if _default is None:
            _default = build_default_client()
        return _default


def set_default_client(client: LLMClient | None) -> None:
    """Install (or clear, with None) the client used by `complete()`. For tests and the app."""
    global _default
    with _default_lock:
        _default = client


def complete(
    prompt: str,
    *,
    purpose: str,
    model: str | None = None,
    max_tokens: int,
    temperature: float = 0.0,
    json_schema: JsonSchema | None = None,
    role: str | None = None,
    cache_scope: str | None = None,
) -> Result:
    return get_default_client().complete(
        prompt,
        purpose=purpose,
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        json_schema=json_schema,
        role=role,
        cache_scope=cache_scope,
    )
