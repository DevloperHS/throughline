"""Call ledger: every call, cached or not. SQLite `llm_call` can replace this later."""

from __future__ import annotations

import json
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class LedgerEntry:
    ts: float
    provider: str
    model: str
    cache_hit: bool
    tokens_in: int
    tokens_out: int
    seconds: float
    purpose: str
    status: str  # "ok" | "429" | "503" | "error"
    wait_seconds: float = 0.0


class Ledger(Protocol):
    def record(self, entry: LedgerEntry) -> None: ...

    def entries(self) -> list[LedgerEntry]: ...


class MemoryLedger:
    def __init__(self) -> None:
        self._entries: list[LedgerEntry] = []
        self._lock = threading.Lock()

    def record(self, entry: LedgerEntry) -> None:
        with self._lock:
            self._entries.append(entry)

    def entries(self) -> list[LedgerEntry]:
        with self._lock:
            return list(self._entries)


class JsonlLedger(MemoryLedger):
    """In-memory list plus an append-only JSONL file (existing lines are loaded)."""

    def __init__(self, path: Path | str | None) -> None:
        super().__init__()
        self.path = Path(path) if path else None
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._entries.append(LedgerEntry(**json.loads(line)))

    def record(self, entry: LedgerEntry) -> None:
        with self._lock:
            self._entries.append(entry)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")


def percentile(values: list[float], q: float) -> float | None:
    """Linear-interpolation percentile, q in [0, 100]. None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def summarize(entries: list[LedgerEntry]) -> dict[str, Any]:
    """Counts by status, token totals, and p50/p95 seconds over uncached ok calls only."""
    uncached_ok = [e for e in entries if e.status == "ok" and not e.cache_hit]
    secs = [e.seconds for e in uncached_ok]
    return {
        "calls": len(entries),
        "by_status": dict(Counter(e.status for e in entries)),
        "cache_hits": sum(1 for e in entries if e.cache_hit),
        "tokens_in": sum(e.tokens_in for e in uncached_ok),
        "tokens_out": sum(e.tokens_out for e in uncached_ok),
        "cached_tokens": sum(e.tokens_in + e.tokens_out for e in entries if e.cache_hit),
        "wait_seconds": sum(e.wait_seconds for e in entries),
        "p50_seconds": percentile(secs, 50),
        "p95_seconds": percentile(secs, 95),
    }
