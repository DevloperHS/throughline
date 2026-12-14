"""On-disk JSON cache, one file per call."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

EVAL_PREFIX = "eval"


def is_eval_purpose(purpose: str) -> bool:
    return purpose.startswith(EVAL_PREFIX)


def cache_key(provider: str, model: str, prompt: str, params: dict[str, Any]) -> str:
    """sha256 of the canonical JSON of (provider, model, prompt, params).

    `params` must hold every setting that changes the output: max_tokens, temperature,
    json_schema and the model's thinking setting.
    """
    payload = {"provider": provider, "model": model, "prompt": prompt, "params": params}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CacheEntry:
    text: str
    tokens_in: int
    tokens_out: int
    seconds: float
    model: str
    provider: str


class DiskCache:
    """`eval_root` (committed) is used for eval purposes, `other_root` (ignored) otherwise."""

    def __init__(self, eval_root: Path | str, other_root: Path | str) -> None:
        self.eval_root = Path(eval_root)
        self.other_root = Path(other_root)

    def root_for(self, purpose: str) -> Path:
        return self.eval_root if is_eval_purpose(purpose) else self.other_root

    def path_for(self, purpose: str, key: str) -> Path:
        return self.root_for(purpose) / f"{key}.json"

    def get(self, purpose: str, key: str) -> CacheEntry | None:
        path = self.path_for(purpose, key)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return CacheEntry(**{k: data[k] for k in CacheEntry.__dataclass_fields__})
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def put(self, purpose: str, key: str, entry: CacheEntry) -> Path:
        path = self.path_for(purpose, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(
            json.dumps({"key": key, **asdict(entry)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, path)
        return path
