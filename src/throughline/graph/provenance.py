"""Recover the source article of a retrieved relation (groundwork for citations).

Why this exists: on an ``as_of`` read earlier than the date a fact became visible through its
source (a backfilled article read at the relation's own date, before the article was published),
SelfGraph returns the relation with ``source_id=None`` and ``source_ids=[]`` and no passage, even
though the relation itself is shown. The evidence is in the graph but is not attributed at that
read time. This module attributes it from data the app holds: the article metadata keyed by URL
and, as fallbacks, the supporting quote or the relation's endpoint names.

Order of attempts, each reported in ``SourceMatch.how``:

1. ``source_ids``: the record's own source URL (works for current reads and ``known_at`` reads).
2. ``quote_passage``: the quote, found in a retrieved passage; the passage's URL.
3. ``quote_body``: the quote, found in the body of a known article.
4. ``endpoints``: both endpoint names found in one retrieved passage or article body. Accepted
   only when exactly one source matches; anything else returns ``None`` rather than guess.

Limits: a quote found in several articles (syndicated copies) is returned with ``ambiguous=True``
and the first candidate by published date; the endpoint fallback is a heuristic and is the weakest
signal, so callers should show it as such.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

_REL_RE = re.compile(r"^\s*(?P<a>.+?)\s*-\[(?P<t>[^\]]+)\]->\s*(?P<b>.+?)\s*(?:\[conflict\])?\s*$")
_PUNCT = {
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
    "–": "-",
    "—": "-",
    " ": " ",
}


@dataclass(frozen=True)
class SourceMatch:
    url: str
    article: Any | None  # whatever the caller keyed by URL (an Article, a row, a dict)
    how: str  # source_ids | quote_passage | quote_body | endpoints
    ambiguous: bool = False
    candidates: tuple[str, ...] = ()


def normalise(text: str) -> str:
    """Lowercase, fold curly quotes and dashes, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)
    for src, dst in _PUNCT.items():
        text = text.replace(src, dst)
    return " ".join(text.lower().split())


def relation_endpoints(text: str) -> tuple[str, str] | None:
    """Endpoint names from a context line ``A -[TYPE]-> B``; ``None`` if it is not one."""
    m = _REL_RE.match(text or "")
    if not m:
        return None
    return m.group("a").strip(), m.group("b").strip()


def _published_key(article: Any) -> str:
    value = getattr(article, "published_at", None)
    if value is None and isinstance(article, Mapping):
        value = article.get("published_at")
    return str(value) if value is not None else "9999"


def _body(article: Any) -> str:
    body = getattr(article, "body", None)
    if body is None and isinstance(article, Mapping):
        body = article.get("body")
    return body or ""


def _pick(urls: list[str], articles: Mapping[str, Any], how: str) -> SourceMatch | None:
    if not urls:
        return None
    ordered = sorted(dict.fromkeys(urls), key=lambda u: (_published_key(articles.get(u)), u))
    return SourceMatch(
        url=ordered[0],
        article=articles.get(ordered[0]),
        how=how,
        ambiguous=len(ordered) > 1,
        candidates=tuple(ordered),
    )


def _passage_urls(passages: Iterable[Any], needles: list[str]) -> list[str]:
    out = []
    for p in passages:
        if getattr(p, "kind", "passage") != "passage" or not getattr(p, "source_id", None):
            continue
        text = normalise(getattr(p, "text", "") or "")
        if all(n in text for n in needles):
            out.append(p.source_id)
    return out


def _body_urls(articles: Mapping[str, Any], needles: list[str]) -> list[str]:
    out = []
    for url, article in articles.items():
        text = normalise(_body(article))
        if text and all(n in text for n in needles):
            out.append(url)
    return out


def source_for_relation(
    record: Any,
    articles: Mapping[str, Any],
    *,
    quote: str | None = None,
    passages: Iterable[Any] = (),
) -> SourceMatch | None:
    """Source article for a retrieved relation record, or ``None`` when it cannot be shown.

    ``record`` is a ``ContextEvidence`` (``source_id``, ``source_ids``, ``text``). ``articles``
    maps URL to the article (or its metadata row; ``body`` is used when present). ``passages``
    are the passage records from the same retrieval. ``quote`` is the relation's stored quote.
    """
    passages = list(passages)
    candidates = [u for u in (getattr(record, "source_ids", None) or []) if u]
    own = getattr(record, "source_id", None)
    if own:
        candidates.append(own)
    for url in candidates:
        if url in articles or not articles:
            return SourceMatch(url=url, article=articles.get(url), how="source_ids")
    if candidates:  # a URL we have no metadata for is still the honest answer
        return SourceMatch(url=candidates[0], article=None, how="source_ids")

    if quote and quote.strip():
        needle = [normalise(quote)]
        match = _pick(_passage_urls(passages, needle), articles, "quote_passage")
        if match:
            return match
        match = _pick(_body_urls(articles, needle), articles, "quote_body")
        if match:
            return match

    ends = relation_endpoints(getattr(record, "text", "") or "")
    if ends:
        needles = [normalise(ends[0]), normalise(ends[1])]
        urls = list(dict.fromkeys(_passage_urls(passages, needles)))
        if not urls:
            urls = _body_urls(articles, needles)
        if len(urls) == 1:
            return SourceMatch(
                url=urls[0], article=articles.get(urls[0]), how="endpoints", candidates=(urls[0],)
            )
    return None
