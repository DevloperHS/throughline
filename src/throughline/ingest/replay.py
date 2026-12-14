"""Offline replay of the built-in extraction over the committed cache (D-140).

``CacheOnlyClient`` answers ``complete()`` only from ``cache/eval/`` and raises ``LLMError`` on a
miss, so nothing here can reach a provider. ``replay_builtin`` runs ``analyse_articles`` over the
corpus in the ingest's fixed packs of 3 with the given rules version.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from throughline.ingest.analyse import (
    DEFAULT_PACK,
    PURPOSE_BUILTIN,
    ArticleExtraction,
    analyse_articles,
)
from throughline.ingest.candidates import Candidate, find_candidates
from throughline.ingest.corpus import Article
from throughline.llm.cache import DiskCache, cache_key
from throughline.llm.config import LLMConfig, load_config
from throughline.llm.types import LLMError, Result


class CacheOnlyClient:
    """A client that reads the committed cache and never calls a provider."""

    def __init__(self, config: LLMConfig | None = None) -> None:
        self.config = config or load_config()
        root = self.config.root
        self.cache = DiskCache(root / "cache" / "eval", root / ".cache" / "llm")
        self.hits = 0
        self.misses = 0

    def complete(
        self,
        prompt: str,
        *,
        purpose: str,
        role: str | None = None,
        max_tokens: int,
        temperature: float = 0.0,
        json_schema: dict[str, Any] | None = None,
        cache_scope: str | None = None,
        model: str | None = None,
    ) -> Result:
        for name in self.config.chain(role) if role else []:
            mc = self.config.model(name)
            params = {
                "max_tokens": max_tokens,
                "temperature": temperature,
                "json_schema": json_schema,
                "thinking": mc.thinking,
            }
            entry = self.cache.get(
                purpose, cache_key(mc.provider, name, prompt, params), cache_scope
            )
            if entry is not None:
                self.hits += 1
                return Result(
                    text=entry.text,
                    tokens_in=entry.tokens_in,
                    tokens_out=entry.tokens_out,
                    seconds=entry.seconds,
                    cache_hit=True,
                    model=entry.model,
                    provider=entry.provider,
                    calls=0,
                )
        self.misses += 1
        raise LLMError("cache miss (offline replay never calls a provider)")


def replay_builtin(
    articles: Sequence[Article],
    client: CacheOnlyClient,
    rules_version: str,
    pack: int = DEFAULT_PACK,
    candidates: Callable[[str], list[Candidate]] = find_candidates,
) -> list[ArticleExtraction]:
    out: list[ArticleExtraction] = []
    for i in range(0, len(articles), pack):
        out.extend(
            analyse_articles(
                list(articles[i : i + pack]),
                client=client,
                pack=pack,
                candidates=candidates,
                purpose=PURPOSE_BUILTIN,
                rules_version=rules_version,
            )
        )
    return out


def builtin_cache_files(root: Path) -> int:
    d = root / "cache" / "eval"
    return len(list(d.glob("*.json"))) if d.is_dir() else 0
