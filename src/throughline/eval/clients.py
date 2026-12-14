"""LLM client for eval runs: the default client's settings with an optional cache root override.

``--cache-root`` points the committed (eval) cache at another directory, so a smoke run never
adds files to ``cache/eval/``. ``--fresh`` ignores existing cache entries (it still writes).
"""

from __future__ import annotations

from pathlib import Path

from throughline.llm.cache import CacheEntry, DiskCache
from throughline.llm.client import LLMClient, build_default_client, get_default_client


class FreshCache(DiskCache):
    """Never returns a cached entry; still writes new ones."""

    def get(self, purpose: str, key: str, scope: str | None = None) -> CacheEntry | None:
        return None


def build_eval_client(cache_root: Path | str | None = None, *, fresh: bool = False) -> LLMClient:
    if cache_root is None and not fresh:
        return get_default_client()
    client = build_default_client()
    root = Path(cache_root) if cache_root is not None else client.cache.eval_root
    cache_cls = FreshCache if fresh else DiskCache
    client.cache = cache_cls(root, client.cache.other_root)
    return client
