"""MultiHop-RAG corpus and query loader.

Design follows the real files (inspected for issue #6): ``corpus.json`` is a list of objects with
``title, author, source, published_at, category, url, body``; ``MultiHopRAG.json`` is a list of
``query, answer, question_type, evidence_list``. Loading never raises on bad records: problems
are collected as :class:`Issue` entries so a report can be printed.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

QUESTION_TYPES = ("comparison_query", "inference_query", "temporal_query", "null_query")
EXAMPLE_TYPES = ("comparison_query", "inference_query", "temporal_query")

_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d",
    "%d %B %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%m/%d/%Y",
)


@dataclass(frozen=True)
class Issue:
    """A problem found while loading, kept instead of raising."""

    kind: str
    ref: str
    detail: str = ""


@dataclass(frozen=True)
class Article:
    """One news article. ``url`` is the source id used everywhere else."""

    url: str
    title: str
    body: str
    outlet: str | None = None
    author: str | None = None
    category: str | None = None
    published_at: datetime | None = None

    @property
    def published_date(self) -> date | None:
        return self.published_at.date() if self.published_at else None

    @property
    def published_iso(self) -> str | None:
        return self.published_at.isoformat() if self.published_at else None


@dataclass(frozen=True)
class Evidence:
    """One supporting article reference inside a query."""

    url: str
    title: str
    outlet: str | None = None
    author: str | None = None
    category: str | None = None
    published_at: str | None = None
    fact: str = ""


@dataclass(frozen=True)
class Query:
    """One benchmark question. ``index`` is the position in the file and the stable id."""

    index: int
    text: str
    answer: str
    question_type: str
    evidence: tuple[Evidence, ...] = ()

    @property
    def id(self) -> str:
        return f"q{self.index:04d}"


@dataclass
class CorpusLoad:
    articles: list[Article] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


@dataclass
class QueryLoad:
    queries: list[Query] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_sha256(path: Path | str, expected: str) -> bool:
    """True when the file's sha256 equals ``expected`` (case and surrounding space ignored)."""
    return bool(expected.strip()) and sha256_file(path) == expected.strip().lower()


def parse_date(value: object) -> datetime | None:
    """Parse a date string to a timezone-aware datetime (naive values are taken as UTC).

    Returns None when nothing matches; never raises.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    if dt is None:
        try:
            dt = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            dt = None
    if dt is None:
        for fmt in _DATE_FORMATS:
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _clean(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _read_json_list(path: Path | str) -> list:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a JSON list at the top level")
    return data


def parse_corpus(records: Iterable[object]) -> CorpusLoad:
    """Turn raw records into articles; duplicates by URL keep the first one."""
    out = CorpusLoad()
    seen: set[str] = set()
    for i, rec in enumerate(records):
        ref = f"record {i}"
        if not isinstance(rec, dict):
            out.issues.append(Issue("not_an_object", ref))
            continue
        url = _clean(rec.get("url"))
        if url is None:
            out.issues.append(Issue("missing_url", ref, "skipped: no source id"))
            continue
        if url in seen:
            out.issues.append(Issue("duplicate_url", url, "kept the first occurrence"))
            continue
        seen.add(url)
        title = _clean(rec.get("title"))
        if title is None:
            out.issues.append(Issue("missing_title", url))
        outlet = _clean(rec.get("source"))
        if outlet is None:
            out.issues.append(Issue("missing_outlet", url))
        raw_date = rec.get("published_at")
        published = parse_date(raw_date)
        if published is None:
            out.issues.append(Issue("bad_date", url, repr(raw_date)))
        body = rec.get("body")
        body = body.strip() if isinstance(body, str) else ""
        if not body:
            out.issues.append(Issue("empty_body", url))
        out.articles.append(
            Article(
                url=url,
                title=title or "",
                body=body,
                outlet=outlet,
                author=_clean(rec.get("author")),
                category=_clean(rec.get("category")),
                published_at=published,
            )
        )
    return out


def load_corpus_report(path: Path | str) -> CorpusLoad:
    return parse_corpus(_read_json_list(path))


def load_corpus(path: Path | str) -> list[Article]:
    """Parse ``corpus.json`` into articles (problems are dropped; use the report for them)."""
    return load_corpus_report(path).articles


def date_range(articles: Iterable[Article]) -> tuple[date, date] | None:
    """(earliest, latest) published date over articles that have one, else None."""
    dates = [a.published_date for a in articles if a.published_date is not None]
    if not dates:
        return None
    return min(dates), max(dates)


def parse_queries(records: Iterable[object]) -> QueryLoad:
    out = QueryLoad()
    for i, rec in enumerate(records):
        ref = f"record {i}"
        if not isinstance(rec, dict):
            out.issues.append(Issue("not_an_object", ref))
            continue
        text = _clean(rec.get("query"))
        if text is None:
            out.issues.append(Issue("missing_query", ref, "skipped"))
            continue
        qtype = _clean(rec.get("question_type")) or "unknown"
        if qtype not in QUESTION_TYPES:
            out.issues.append(Issue("unknown_question_type", ref, qtype))
        evidence = []
        for ev in rec.get("evidence_list") or []:
            if not isinstance(ev, dict) or not _clean(ev.get("url")):
                out.issues.append(Issue("bad_evidence", ref))
                continue
            evidence.append(
                Evidence(
                    url=ev["url"].strip(),
                    title=_clean(ev.get("title")) or "",
                    outlet=_clean(ev.get("source")),
                    author=_clean(ev.get("author")),
                    category=_clean(ev.get("category")),
                    published_at=_clean(ev.get("published_at")),
                    fact=_clean(ev.get("fact")) or "",
                )
            )
        answer = rec.get("answer")
        out.queries.append(
            Query(
                index=i,
                text=text,
                answer=answer.strip() if isinstance(answer, str) else "",
                question_type=qtype,
                evidence=tuple(evidence),
            )
        )
    return out


def load_queries_report(path: Path | str) -> QueryLoad:
    return parse_queries(_read_json_list(path))


def load_queries(path: Path | str) -> list[Query]:
    """Parse ``MultiHopRAG.json`` into typed queries."""
    return load_queries_report(path).queries


def count_by_type(queries: Iterable[Query]) -> dict[str, int]:
    return dict(Counter(q.question_type for q in queries))


def select_examples(
    queries: Iterable[Query],
    seed: int | str,
    types: Iterable[str] = EXAMPLE_TYPES,
    max_query_chars: int = 200,
    max_answer_chars: int = 40,
) -> list[Query]:
    """Pick one query per type, deterministically for a seed.

    Candidates are queries of that type with a short question and a short, non-empty gold
    answer, ordered by file index; one is drawn with ``random.Random(f"{seed}:{type}")``. When
    no candidate meets the length limits the shortest question of the type is used.
    """
    pool = list(queries)
    picked: list[Query] = []
    for qtype in types:
        of_type = sorted((q for q in pool if q.question_type == qtype), key=lambda q: q.index)
        if not of_type:
            continue
        short = [
            q
            for q in of_type
            if len(q.text) <= max_query_chars and 0 < len(q.answer) <= max_answer_chars
        ]
        if short:
            picked.append(random.Random(f"{seed}:{qtype}").choice(short))
        else:
            picked.append(min(of_type, key=lambda q: (len(q.text), q.index)))
    return picked
