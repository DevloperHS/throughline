"""Source catalogs."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from throughline.answer.catalog import (
    ArticleMeta,
    CorpusCatalog,
    InMemoryCatalog,
    SourceCatalog,
    meta_from_article,
)
from throughline.ingest.corpus import Article


def test_in_memory_catalog_lookup_and_protocol():
    when = datetime(2023, 10, 7, tzinfo=UTC)
    cat = InMemoryCatalog(
        [
            ArticleMeta("https://a.test/1", "One", "The Wire", when),
            Article(url="https://a.test/2", title="Two", body="b", outlet="The Verge"),
        ]
    )
    assert isinstance(cat, SourceCatalog) and len(cat) == 2
    assert cat.lookup("https://a.test/1").published_at == when
    assert cat.lookup("https://a.test/2") == meta_from_article(
        Article(url="https://a.test/2", title="Two", body="b", outlet="The Verge")
    )
    assert cat.lookup("https://nope.test") is None


def test_corpus_catalog_reads_the_corpus_file(tmp_path):
    path = tmp_path / "corpus.json"
    path.write_text(
        json.dumps(
            [
                {
                    "title": "Headline",
                    "author": "Pat",
                    "source": "TechCrunch",
                    "published_at": "2023-10-07 12:00:00",
                    "category": "tech",
                    "url": "https://t.test/a",
                    "body": "Text of the story.",
                }
            ]
        ),
        encoding="utf-8",
    )
    cat = CorpusCatalog(path)
    meta = cat.lookup("https://t.test/a")
    assert meta.title == "Headline" and meta.outlet == "TechCrunch"
    assert meta.published_at.date().isoformat() == "2023-10-07"
    assert cat.available and len(cat) == 1


def test_corpus_catalog_without_the_file_is_empty_not_an_error(tmp_path):
    cat = CorpusCatalog(tmp_path / "missing.json")
    assert cat.lookup("https://t.test/a") is None
    assert not cat.available and len(cat) == 0


def test_corpus_catalog_with_a_broken_file_is_empty(tmp_path):
    path = tmp_path / "corpus.json"
    path.write_text("{not json", encoding="utf-8")
    cat = CorpusCatalog(path)
    assert cat.lookup("x") is None and not cat.available
