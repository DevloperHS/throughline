"""Source catalogs: map an article URL (the SelfGraph source id) to its title, outlet and date.

``CorpusCatalog`` reads the built-in workspace's ``data/raw/corpus.json`` (it degrades to an
empty catalog when the file is absent). ``InMemoryCatalog`` serves tests. Later issues add a
catalog backed by the app database.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

from throughline.ingest.corpus import Article, load_corpus

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CORPUS = ROOT / "data" / "raw" / "corpus.json"


@dataclass(frozen=True)
class ArticleMeta:
    url: str
    title: str
    outlet: str | None = None
    published_at: datetime | None = None


@runtime_checkable
class SourceCatalog(Protocol):
    def lookup(self, url: str) -> ArticleMeta | None: ...


def meta_from_article(article: Article) -> ArticleMeta:
    return ArticleMeta(article.url, article.title, article.outlet, article.published_at)


class InMemoryCatalog:
    def __init__(self, items: Iterable[ArticleMeta | Article] = ()) -> None:
        self._items: dict[str, ArticleMeta] = {}
        for item in items:
            self.add(item)

    def add(self, item: ArticleMeta | Article) -> None:
        meta = meta_from_article(item) if isinstance(item, Article) else item
        self._items[meta.url] = meta

    def lookup(self, url: str) -> ArticleMeta | None:
        return self._items.get(url)

    def __len__(self) -> int:
        return len(self._items)


class CorpusCatalog(InMemoryCatalog):
    """Catalog of the built-in workspace, loaded lazily from the raw corpus file."""

    def __init__(self, path: Path | str | None = None) -> None:
        super().__init__()
        self.path = Path(path) if path else DEFAULT_CORPUS
        self.loaded = False
        self.available = False

    def _load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        if not self.path.is_file():
            return
        try:
            for article in load_corpus(self.path):
                self.add(article)
            self.available = True
        except (OSError, ValueError):
            self._items.clear()

    def lookup(self, url: str) -> ArticleMeta | None:
        self._load()
        return super().lookup(url)

    def __len__(self) -> int:
        self._load()
        return super().__len__()
