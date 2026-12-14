from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from throughline.ingest.corpus import (
    Article,
    date_range,
    load_corpus,
    load_corpus_report,
    parse_corpus,
    parse_date,
    sha256_file,
    verify_sha256,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CORPUS = FIXTURES / "corpus_small.json"


def kinds(load):
    return sorted(i.kind for i in load.issues)


def test_fixture_counts_and_duplicate_dropped():
    load = load_corpus_report(CORPUS)
    assert len(load.articles) == 11  # 12 records, one duplicate URL dropped
    dup = [i for i in load.issues if i.kind == "duplicate_url"]
    assert [i.ref for i in dup] == ["https://example.test/news/dup"]
    kept = next(a for a in load.articles if a.url.endswith("/dup"))
    assert kept.title == "Original of duplicate"


def test_issue_kinds_collected_not_raised():
    load = load_corpus_report(CORPUS)
    assert kinds(load) == ["bad_date", "duplicate_url", "empty_body", "missing_outlet"]


def test_missing_outlet_and_author_are_none():
    arts = {a.title: a for a in load_corpus(CORPUS)}
    assert arts["Missing outlet piece"].outlet is None
    assert arts["Globex responds"].author is None
    assert arts["Shares move on rumours"].author is None  # empty string becomes None


def test_empty_body_is_kept_and_flagged():
    arts = {a.title: a for a in load_corpus(CORPUS)}
    assert arts["Empty body"].body == ""


def test_dates_are_timezone_aware_and_normalised():
    arts = {a.title: a for a in load_corpus(CORPUS)}
    assert arts["Acme announces bid"].published_at == datetime(2023, 9, 26, 5, 26, 5, tzinfo=UTC)
    assert arts["Odd date format"].published_at == datetime(2023, 11, 14, tzinfo=UTC)
    assert arts["RFC date format"].published_date == date(2023, 11, 21)
    assert arts["RFC date format"].published_iso == "2023-11-21T10:00:00+00:00"
    assert all(a.published_at is None or a.published_at.tzinfo for a in arts.values())


def test_unparseable_date_gives_none_and_does_not_crash():
    arts = {a.title: a for a in load_corpus(CORPUS)}
    assert arts["Bad date"].published_at is None
    assert arts["Bad date"].published_iso is None


def test_date_range_is_computed_from_data():
    assert date_range(load_corpus(CORPUS)) == (date(2023, 9, 26), date(2023, 12, 25))
    shifted = [
        Article(url="u1", title="t", body="b", published_at=datetime(2020, 1, 5, tzinfo=UTC))
    ]
    shifted.append(
        Article(url="u2", title="t", body="b", published_at=datetime(2020, 3, 1, tzinfo=UTC))
    )
    shifted.append(Article(url="u3", title="t", body="b"))  # undated, ignored
    assert date_range(shifted) == (date(2020, 1, 5), date(2020, 3, 1))


def test_date_range_empty_is_none():
    assert date_range([]) is None
    assert date_range([Article(url="u", title="t", body="b")]) is None


def test_parse_corpus_survives_garbage_records():
    load = parse_corpus([None, {"title": "no url"}, {"url": "u", "published_at": 5}, "x"])
    assert [a.url for a in load.articles] == ["u"]
    assert kinds(load) == [
        "bad_date",
        "empty_body",
        "missing_outlet",
        "missing_title",
        "missing_url",
        "not_an_object",
        "not_an_object",
    ]


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2023-10-03T10:00:00Z", datetime(2023, 10, 3, 10, tzinfo=UTC)),
        ("2023-10-03", datetime(2023, 10, 3, tzinfo=UTC)),
        ("October 3, 2023", datetime(2023, 10, 3, tzinfo=UTC)),
        ("", None),
        (None, None),
        (20231003, None),
        ("not a date", None),
    ],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


def test_sha256_verification(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"hello")
    digest = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert sha256_file(f) == digest
    assert verify_sha256(f, digest)
    assert verify_sha256(f, digest.upper() + "\n")
    assert not verify_sha256(f, "0" * 64)
    assert not verify_sha256(f, "")
    f.write_bytes(b"changed")
    assert not verify_sha256(f, digest)
