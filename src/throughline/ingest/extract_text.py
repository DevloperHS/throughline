"""Article text and metadata from raw HTML (SPEC 6.1 steps 2 and 3).

trafilatura first, readability-lxml as fallback. Both are imported lazily because CI installs
only the light ``fetch`` extra. Nothing raises: failures end in ``reason``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from throughline.ingest.dates import UNKNOWN_TODAY, pick_date

MIN_CHARS = 600
MIN_STOPWORD_RATIO = 0.15
_MIN_WORDS_FOR_LANG = 40

_STOPWORDS = frozenset(
    "the of and to in a is that for it as with was on be by at this from are or an have has "
    "had not but they his her he she we you their which will would there been more were said "
    "also its who after than into about over one all can when what up out so if no new".split()
)
_SECOND_LEVEL = {"co", "com", "org", "ac", "gov", "net"}


@dataclass
class Extracted:
    title: str | None
    outlet: str | None
    author: str | None
    published_at: datetime | None
    date_source: str
    text: str
    language: str | None
    reason: str | None


def registered_domain(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    labels = host.split(".")
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:]) if len(labels) >= 2 else host


def normalise_text(text: str) -> str:
    """Collapse whitespace inside paragraphs, keep paragraph breaks as blank lines."""
    paras = [re.sub(r"[ \t\r\f\v\u00a0]+", " ", p).strip() for p in re.split(r"\n\s*\n|\n", text)]
    return "\n\n".join(p for p in paras if p)


def english_ratio(text: str) -> float:
    words = re.findall(r"[^\W\d_]+", text[:6000].lower())
    if len(words) < _MIN_WORDS_FOR_LANG:
        return 1.0 if words else 0.0
    return sum(w in _STOPWORDS for w in words) / len(words)


def page_meta(html: str) -> dict:
    """Pull date candidates, site name, title, author from the page markup. Never raises."""
    out: dict = {}
    try:
        from lxml import html as lh

        tree = lh.fromstring(html)
    except Exception:
        return out

    def meta(*names: str) -> str | None:
        for n in names:
            for el in tree.xpath(f'//meta[@property="{n}" or @name="{n}" or @itemprop="{n}"]'):
                v = (el.get("content") or "").strip()
                if v:
                    return v
        return None

    for script in tree.xpath('//script[@type="application/ld+json"]'):
        try:
            data = json.loads(script.text_content())
        except ValueError:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                if node.get("datePublished") and "json_ld" not in out:
                    out["json_ld"] = node["datePublished"]
                if node.get("@graph"):
                    stack.append(node["@graph"])
    og = meta(
        "article:published_time",
        "og:article:published_time",
        "datePublished",
        "date",
        "pubdate",
        "DC.date.issued",
        "parsely-pub-date",
    )
    if og:
        out["og_published"] = og
    times = tree.xpath('//time[@datetime and @itemprop="datePublished"]/@datetime') or tree.xpath(
        "//time[@datetime]/@datetime"
    )
    if times:
        out["time_tag"] = times[0]
    out["site_name"] = meta("og:site_name", "application-name")
    out["og_title"] = meta("og:title", "twitter:title")
    out["author"] = meta("author", "article:author")
    titles = tree.xpath("//title/text()")
    out["html_title"] = titles[0].strip() if titles else None
    return out


def _trafilatura(html: str, url: str) -> dict:
    try:
        import trafilatura

        raw = trafilatura.extract(
            html,
            url=url,
            output_format="json",
            with_metadata=True,
            include_comments=False,
            include_tables=False,
            date_extraction_params={"extensive_search": False},
        )
        return json.loads(raw) if raw else {}
    except Exception:
        return {}


def _readability(html: str) -> tuple[str, str | None]:
    try:
        from lxml import html as lh
        from readability import Document

        doc = Document(html)
        body = lh.fromstring(doc.summary(html_partial=True))
        paras = [p.text_content() for p in body.xpath("//p | //h2 | //h3 | //li")]
        text = "\n\n".join(p.strip() for p in paras if p.strip())
        if not text:
            text = body.text_content()
        return text, doc.short_title() or None
    except Exception:
        return "", None


def extract_article(
    html: str | None,
    url: str,
    *,
    feed_entry: object | None = None,
    user_value: object | None = None,
    now: datetime | None = None,
) -> Extracted:
    """Extract title, outlet, author, date and body text. Never raises."""

    def empty(reason: str) -> Extracted:
        return Extracted(None, None, None, None, UNKNOWN_TODAY, "", None, reason)

    if not html or not html.strip():
        return empty("extraction_failed")
    try:
        meta = page_meta(html)
        traf = _trafilatura(html, url)
        text = normalise_text(traf.get("text") or "")
        title = traf.get("title")
        if len(text) < MIN_CHARS:
            alt, alt_title = _readability(html)
            alt = normalise_text(alt)
            if len(alt) > len(text):
                text = alt
                title = title or alt_title
        title = (title or meta.get("og_title") or meta.get("html_title") or "").strip() or None
        outlet = meta.get("site_name") or traf.get("sitename") or registered_domain(url)
        author = traf.get("author") or meta.get("author")
        dmeta = {k: meta.get(k) for k in ("json_ld", "og_published", "time_tag")}
        dmeta["trafilatura"] = traf.get("date")
        picked, source = pick_date(dmeta, feed_entry, user_value, now)
        published = None if source == UNKNOWN_TODAY else picked
        ratio = english_ratio(text)
        language = "en" if ratio >= MIN_STOPWORD_RATIO else "other"
        reason = None
        if not text:
            reason = "extraction_failed"
        elif len(text) < MIN_CHARS:
            reason = "too_short"
        elif language != "en":
            reason = "non_english"
        return Extracted(
            title, outlet, author, published, source, text, language if text else None, reason
        )
    except Exception:
        return empty("extraction_failed")
