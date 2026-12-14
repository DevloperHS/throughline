"""Published-date choice: page metadata, then feed entry, then user value, then unknown_today."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

MIN_YEAR = 1995
UNKNOWN_TODAY = "unknown_today"

_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M%z",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d",
    "%d %B %Y",
    "%d %b %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%b. %d, %Y",
    "%B %d %Y",
    "%d.%m.%Y",
    "%m/%d/%Y",
)


def parse_date(value: object) -> datetime | None:
    """Parse many formats to a timezone-aware UTC datetime, or None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        if hasattr(value, "timetuple") and not isinstance(value, str | bytes):
            # date objects and time.struct_time-like values
            try:
                dt = datetime(value.year, value.month, value.day)  # type: ignore[attr-defined]
            except Exception:
                return None
        else:
            dt = _parse_str(str(value))
    if dt is None:
        return None
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return dt


def _parse_str(raw: str) -> datetime | None:
    s = raw.strip()
    if not s:
        return None
    s = re.sub(r"\s+", " ", s)
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s) if re.search(r"T.*[+-]\d{4}$", s) else s
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        pass
    s2 = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s)
    s2 = re.sub(r"\s*\([^)]*\)$", "", s2)
    s2 = re.sub(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+", "", s2, flags=re.I)
    for fmt in _FORMATS:
        for cand in (s, s2, s2.replace("+00:00", "+0000")):
            try:
                return datetime.strptime(cand, fmt)
            except ValueError:
                continue
    try:
        return parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        return None


def valid_date(dt: datetime | None, now: datetime) -> datetime | None:
    """Reject dates before 1995 or more than a day in the future."""
    if dt is None or dt.year < MIN_YEAR or dt > now + timedelta(days=1):
        return None
    return dt


def page_candidates(meta: dict) -> list[object]:
    """Page-metadata values in trust order: JSON-LD, og, time tag, trafilatura."""
    keys = ("json_ld", "og_published", "time_tag", "trafilatura")
    return [meta.get(k) for k in keys]


def pick_date(
    page_meta: dict | None,
    feed_entry: object | None = None,
    user_value: object | None = None,
    now: datetime | None = None,
) -> tuple[datetime, str]:
    """Return (datetime in UTC, date_source).

    ``page_meta`` keys: ``json_ld``, ``og_published``, ``time_tag``, ``trafilatura``.
    ``feed_entry`` is a date value or a dict with ``published``/``updated``.
    Sources: ``page:<key>``, ``feed``, ``user``, ``unknown_today``.
    """
    now = (now or datetime.now(UTC)).astimezone(UTC)
    meta = page_meta or {}
    for key in ("json_ld", "og_published", "time_tag", "trafilatura"):
        dt = valid_date(parse_date(meta.get(key)), now)
        if dt:
            return dt, f"page:{key}"
    feed_val = feed_entry
    if isinstance(feed_entry, dict):
        feed_val = feed_entry.get("published") or feed_entry.get("updated")
    dt = valid_date(parse_date(feed_val), now)
    if dt:
        return dt, "feed"
    dt = valid_date(parse_date(user_value), now)
    if dt:
        return dt, "user"
    return now, UNKNOWN_TODAY
