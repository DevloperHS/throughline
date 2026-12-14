from datetime import UTC, datetime

import pytest

from throughline.ingest.dates import UNKNOWN_TODAY, parse_date, pick_date

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2023-09-26T14:30:00-05:00", datetime(2023, 9, 26, 19, 30, tzinfo=UTC)),
        ("2023-10-02T08:00:00Z", datetime(2023, 10, 2, 8, 0, tzinfo=UTC)),
        ("2023-10-02", datetime(2023, 10, 2, tzinfo=UTC)),
        ("2023-10-02 08:15:00", datetime(2023, 10, 2, 8, 15, tzinfo=UTC)),
        ("Mon, 02 Oct 2023 08:00:00 GMT", datetime(2023, 10, 2, 8, 0, tzinfo=UTC)),
        ("October 2, 2023", datetime(2023, 10, 2, tzinfo=UTC)),
        ("Oct 2, 2023", datetime(2023, 10, 2, tzinfo=UTC)),
        ("2 October 2023", datetime(2023, 10, 2, tzinfo=UTC)),
        ("2023/10/02", datetime(2023, 10, 2, tzinfo=UTC)),
        ("2023-10-02T08:00:00+0200", datetime(2023, 10, 2, 6, 0, tzinfo=UTC)),
    ],
)
def test_parse_formats(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["", "not a date", None, "13/45/2023"])
def test_parse_garbage(raw):
    assert parse_date(raw) is None


def test_page_beats_feed_and_user():
    dt, src = pick_date({"og_published": "2023-10-02"}, "2020-01-01", "2019-01-01", NOW)
    assert (dt.year, src) == (2023, "page:og_published")


def test_json_ld_beats_og_and_time():
    meta = {"json_ld": "2023-01-01", "og_published": "2023-02-02", "time_tag": "2023-03-03"}
    assert pick_date(meta, now=NOW)[1] == "page:json_ld"


def test_time_tag_and_trafilatura_sources():
    assert pick_date({"time_tag": "2023-03-03"}, now=NOW)[1] == "page:time_tag"
    assert pick_date({"trafilatura": "2023-03-03"}, now=NOW)[1] == "page:trafilatura"


def test_feed_when_no_page():
    dt, src = pick_date({}, {"published": "Mon, 02 Oct 2023 08:00:00 GMT"}, "2019-01-01", NOW)
    assert (dt.day, src) == (2, "feed")


def test_user_when_no_page_or_feed():
    dt, src = pick_date(None, None, "2021-05-06", NOW)
    assert (dt.year, src) == (2021, "user")


def test_unknown_today_flagged():
    dt, src = pick_date({}, None, None, NOW)
    assert src == UNKNOWN_TODAY and dt == NOW


def test_future_and_ancient_rejected_fall_through():
    dt, src = pick_date({"json_ld": "2030-01-01"}, "1990-01-01", "2021-05-06", NOW)
    assert src == "user"
    assert pick_date({"json_ld": "1994-12-31"}, now=NOW)[1] == UNKNOWN_TODAY


def test_within_a_day_future_allowed():
    assert pick_date({"json_ld": "2026-12-16T00:00:00Z"}, now=NOW)[1] == "page:json_ld"
