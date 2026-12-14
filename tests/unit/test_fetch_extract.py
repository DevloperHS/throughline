from datetime import UTC, datetime
from pathlib import Path

import pytest

from throughline.ingest.extract_text import extract_article, registered_domain

pytest.importorskip("trafilatura")
pytest.importorskip("readability")

FIX = Path(__file__).parent.parent / "fixtures" / "html"
NOW = datetime(2026, 12, 15, tzinfo=UTC)


def load(name: str) -> str:
    return (FIX / name).read_text("utf-8")


def test_jsonld_article():
    r = extract_article(load("article_jsonld.html"), "https://example.com/a/b", now=NOW)
    assert r.reason is None
    assert r.date_source == "page:json_ld"
    assert r.published_at == datetime(2023, 9, 26, 19, 30, tzinfo=UTC)
    assert r.outlet == "Example News"
    assert r.title and "Company buys startup" in r.title
    assert len(r.text) > 600 and "\n\n" in r.text
    assert r.language == "en"


def test_og_only_date():
    r = extract_article(load("article_og_only.html"), "https://example.com/a/b", now=NOW)
    assert r.date_source == "page:og_published"
    assert r.published_at == datetime(2023, 10, 2, 8, 0, tzinfo=UTC)


def test_time_tag_date():
    r = extract_article(load("time_tag.html"), "https://example.com/a/b", now=NOW)
    assert r.date_source == "page:time_tag"


def test_no_date_is_unknown_today_and_outlet_is_domain():
    r = extract_article(load("article_no_date.html"), "https://www.techcrunch.com/x/y", now=NOW)
    assert r.reason is None
    assert r.published_at is None and r.date_source == "unknown_today"
    assert r.outlet == "techcrunch.com"


def test_feed_date_used_when_page_has_none():
    r = extract_article(
        load("article_no_date.html"), "https://example.com/a/b", feed_entry="2023-05-05", now=NOW
    )
    assert r.date_source == "feed"


@pytest.mark.parametrize("name", ["js_shell.html", "short.html"])
def test_too_short(name):
    assert extract_article(load(name), "https://example.com/a/b", now=NOW).reason in (
        "too_short",
        "extraction_failed",
    )


def test_zero_text_is_extraction_failed():
    r = extract_article(load("zero_text.html"), "https://example.com/a/b", now=NOW)
    assert r.reason == "extraction_failed"


def test_non_english_flagged_text_kept():
    r = extract_article(load("non_english.html"), "https://example.com/a/b", now=NOW)
    assert r.reason in ("non_english", "too_short")
    assert r.text


def test_garbage_never_raises():
    assert extract_article(None, "https://x.com/a").reason == "extraction_failed"
    assert extract_article("<<<not html", "https://x.com/a").reason is not None


def test_registered_domain():
    assert registered_domain("https://www.bbc.co.uk/news/x") == "bbc.co.uk"
    assert registered_domain("https://sub.theverge.com/x") == "theverge.com"
