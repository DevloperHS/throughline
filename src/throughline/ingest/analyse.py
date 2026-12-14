"""Analyse articles with one LLM call per pack of articles (SPEC 6.1 steps 5 and 7).

Per article: spaCy candidates are computed, the text is cut to a token budget, up to ``pack``
articles go into one call, and the strict-JSON reply is checked again in code: relation types,
endpoints, supporting quotes and dates. A reply that fails is retried per article; one article
that still fails comes back as ``failed=True, reason="llm_error"`` and never raises.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from throughline.graph.batching import make_entity_id
from throughline.graph.schema import ENTITY_TYPES, RELATION_TYPES, schema_dict
from throughline.ingest.candidates import (
    Candidate,
    find_candidates,
    is_junk_name,
    name_key,
    normalise_name,
)
from throughline.ingest.corpus import Article
from throughline.ingest.rules import (
    DEFAULT_RULES_VERSION,
    RULES_V3,
    apply_relation_rules,
    check_rules_version,
    decide_date,
    drop_redundant_related,
    guard_single_valued,
)
from throughline.llm.types import LLMError, Result

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "extract.v2.txt"
PROMPT_VERSION = "extract.v2"
PURPOSE_BUILTIN = "builtin_extract"
PURPOSE_USER = "user_extract"
ROLE = "extraction"

DEFAULT_PACK = 3
MAX_CALL_CHARS = 36_000  # total article characters in one call
MAX_ARTICLE_CHARS = 14_000  # about 3,500 tokens at 4 characters per token
MAX_RELATIONS_PER_ARTICLE = 25
MIN_YEAR, MAX_YEAR = 2000, 2030

STOCK_TOKENS_PER_CHUNK = 512
STOCK_CALLS_PER_CHUNK = 4

DROP_KINDS = (
    "junk_entity",
    "bad_entity_type",
    "bad_type",
    "type_mapped",
    "junk_endpoint",
    "pronoun_endpoint",
    "self_loop",
    "no_quote",
    "quote_unverified",
    "duplicate_relation",
    "over_cap",
    "bad_date",
)

_PRONOUNS = {
    "he",
    "she",
    "it",
    "they",
    "them",
    "him",
    "her",
    "we",
    "you",
    "i",
    "his",
    "hers",
    "its",
    "their",
    "this",
    "that",
    "these",
    "those",
    "who",
    "which",
    "the company",
    "the firm",
    "the group",
    "the organization",
    "the organisation",
    "the man",
    "the woman",
    "the person",
    "the agency",
    "the government",
    "the spokesperson",
    "company",
    "firm",
    "group",
}


# --- data -------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ExtractedEntity:
    name: str
    type: str
    id: str


@dataclass(frozen=True)
class ExtractedRelation:
    from_name: str
    from_type: str
    type: str
    to_name: str
    to_type: str
    event_date: str | None  # relation date, else the article's published date
    quote: str
    quote_verified: bool
    from_id: str = ""
    to_id: str = ""
    date_from_text: bool = False  # True when the date came from the article text
    date_source: str = ""  # rules v3 only: text | article | article_month_only ("" under v2)


@dataclass
class ArticleExtraction:
    url: str
    title: str = ""
    entities: list[ExtractedEntity] = field(default_factory=list)
    relations: list[ExtractedRelation] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    truncated: bool = False
    stock_calls_estimate: int = 0
    # This article's share of the calls behind it (by character length within a packed call).
    calls: float = 0.0
    tokens_in: float = 0.0
    tokens_out: float = 0.0
    seconds: float = 0.0
    cache_hit: bool = False
    failed: bool = False
    reason: str | None = None
    detail: str = ""
    packed_with: int = 1  # articles in the call that produced this result
    model: str | None = None
    prompt_version: str = PROMPT_VERSION
    raw_relations: int = 0  # relations the model returned before validation
    drops: dict[str, int] = field(default_factory=lambda: dict.fromkeys(DROP_KINDS, 0))
    rules_version: str = DEFAULT_RULES_VERSION
    rule_hits: dict[str, int] = field(default_factory=dict)  # v3 rule name -> relations touched

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --- prompt -----------------------------------------------------------------------------------
def load_template() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def prompt_sha256() -> str:
    return hashlib.sha256(load_template().replace("\r\n", "\n").encode("utf-8")).hexdigest()


def prompt_id() -> str:
    """Version and hash line at the top of every prompt: a prompt edit changes the cache key."""
    return f"{PROMPT_VERSION} sha256:{prompt_sha256()[:16]}"


@dataclass(frozen=True)
class _Prep:
    article: Article
    text: str  # what the model sees
    truncated: bool
    candidates: list[Candidate]
    idx: int = 0


_SENTENCE_END = re.compile(r"[.!?][\"'”’)]*(?:\s|$)")


def truncate_text(text: str, max_chars: int = MAX_ARTICLE_CHARS) -> tuple[str, bool]:
    """Cut at the last sentence boundary before max_chars. Returns (text, was_truncated)."""
    text = text.strip()
    if len(text) <= max_chars:
        return text, False
    window = text[:max_chars]
    cut = -1
    for m in _SENTENCE_END.finditer(window):
        cut = m.end()
    if cut < max_chars // 2:  # no usable boundary: fall back to the last line break or space
        cut = max(window.rfind("\n"), window.rfind(" "))
        if cut < max_chars // 2:
            cut = max_chars
    return window[:cut].rstrip(), True


def stock_calls_estimate(text: str) -> int:
    """SelfGraph stock pipeline: tokens = chars / 4, chunks of 512 tokens, 4 calls per chunk."""
    tokens = len(text) / 4
    return math.ceil(tokens / STOCK_TOKENS_PER_CHUNK) * STOCK_CALLS_PER_CHUNK


def _published(article: Article) -> str:
    d = article.published_date
    return d.isoformat() if d else "unknown"


def _render_article(n: int, prep: _Prep) -> str:
    hints = "; ".join(f"{c.name} ({c.label})" for c in prep.candidates) or "none"
    return (
        f"=== ARTICLE {n} ===\n"
        f"Title: {prep.article.title}\n"
        f"Published: {_published(prep.article)}\n"
        f"Candidates: {hints}\n"
        f"Text:\n{prep.text}\n"
    )


def build_prompt(preps: Sequence[_Prep]) -> str:
    body = "\n".join(_render_article(i + 1, p) for i, p in enumerate(preps))
    out = load_template().replace("\r\n", "\n")
    out = out.replace("{{N}}", str(len(preps)))
    out = out.replace("{{ENTITY_TYPES}}", ", ".join(ENTITY_TYPES))
    out = out.replace("{{RELATION_TYPES}}", ", ".join(RELATION_TYPES))
    out = out.replace("{{ARTICLES}}", body)
    return f"[prompt {prompt_id()}]\n{out}"


def response_schema(n: int) -> dict[str, Any]:
    """JSON schema for a reply covering exactly n articles."""
    entity = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "type": {"type": "string", "enum": list(ENTITY_TYPES)},
        },
        "required": ["name", "type"],
    }
    relation = {
        "type": "object",
        "properties": {
            "from": {"type": "string"},
            "type": {"type": "string", "enum": list(RELATION_TYPES)},
            "to": {"type": "string"},
            "date": {"type": "string"},
            "quote": {"type": "string"},
        },
        "required": ["from", "type", "to", "quote"],
    }
    article = {
        "type": "object",
        "properties": {
            "article_index": {"type": "integer"},
            "entities": {"type": "array", "items": entity},
            "relations": {"type": "array", "items": relation},
        },
        "required": ["article_index", "entities", "relations"],
    }
    return {
        "type": "object",
        "properties": {
            "articles": {"type": "array", "items": article, "minItems": n, "maxItems": n}
        },
        "required": ["articles"],
    }


def max_tokens_for(n: int) -> int:
    return 1500 + 2500 * n


# --- validation -------------------------------------------------------------------------------
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord(c): "'" for c in "‘’‚‛′`´"} | {ord(c): '"' for c in "“”„‟″"}
_ELLIPSIS = re.compile(r"\.{3}|…|\[\.\.\.\]")


def normalise_for_quote(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).translate(_DASHES)
    return re.sub(r"\s+", " ", text).strip().casefold()


def quote_in_text(quote: str, haystack_norm: str) -> bool:
    """True when the quote (or every part of it around an ellipsis) occurs in the text."""
    parts = [normalise_for_quote(p).strip(" .") for p in _ELLIPSIS.split(quote)]
    parts = [p for p in parts if p]
    return bool(parts) and all(p in haystack_norm for p in parts)


_DATE_RE = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})")


def parse_iso_date(value: Any) -> tuple[str | None, bool]:
    """Return (ISO date or None, ignored). `ignored` is True for a bad or out-of-range date."""
    if value is None:
        return None, False
    s = str(value).strip()
    if not s or s.casefold() in {"null", "none", "n/a", "unknown"}:
        return None, False
    m = _DATE_RE.match(s)
    if not m:
        return None, True
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None, True
    if not MIN_YEAR <= d.year <= MAX_YEAR:
        return None, True
    return d.isoformat(), False


def _relation_synonyms() -> dict[str, str]:
    """Phrase -> relation type from the schema's synonym lists (`bought` -> ACQUIRED)."""
    out: dict[str, str] = {}
    for rel in schema_dict()["relations"]:
        for phrase in rel.get("synonyms", []):
            out[phrase.casefold()] = rel["type"]
    return out


def normalise_relation_type(raw: Any) -> tuple[str | None, bool]:
    """Return (type or None, mapped). Only schema synonyms are mapped; otherwise None."""
    s = str(raw or "").strip()
    if not s:
        return None, False
    up = re.sub(r"[\s\-]+", "_", s).upper()
    if up in RELATION_TYPES:
        return up, False
    mapped = _relation_synonyms().get(s.casefold())
    return (mapped, True) if mapped else (None, False)


def _entity_type(raw: Any) -> tuple[str, bool]:
    s = str(raw or "").strip()
    for t in ENTITY_TYPES:
        if s.casefold() == t.casefold():
            return t, False
    return "Other", True


def _is_pronoun(name: str) -> bool:
    return name.casefold().strip() in _PRONOUNS


def validate_article(
    item: dict[str, Any], prep: _Prep, rules_version: str = DEFAULT_RULES_VERSION
) -> ArticleExtraction:
    """Check one article's reply and keep only what is supported. Never raises on bad content.

    ``rules_version`` "v2" is the original behaviour (the built-in graph); "v3" adds the checks in
    ``ingest/rules.py`` (D-140).
    """
    v3 = check_rules_version(rules_version) == RULES_V3
    art = prep.article
    out = ArticleExtraction(
        rules_version=rules_version,
        url=art.url,
        title=art.title,
        candidates=list(prep.candidates),
        truncated=prep.truncated,
        stock_calls_estimate=stock_calls_estimate(art.body),
    )
    drops = out.drops
    hay = normalise_for_quote(f"{art.title}\n{prep.text}")
    published = art.published_date.isoformat() if art.published_date else None

    by_key: dict[str, ExtractedEntity] = {}
    by_id: dict[str, ExtractedEntity] = {}

    def add_entity(name: str, type_: str) -> ExtractedEntity | None:
        key = name_key(name)
        if key in by_key:
            return by_key[key]
        try:
            eid = make_entity_id(type_, name)
        except Exception:
            return None
        ent = by_id.get(eid)
        if ent is None:
            ent = ExtractedEntity(name, type_, eid)
            by_id[eid] = ent
            out.entities.append(ent)
        by_key[key] = ent
        return ent

    for e in item.get("entities") or []:
        if not isinstance(e, dict):
            drops["junk_entity"] += 1
            continue
        name = normalise_name(str(e.get("name") or ""))
        if is_junk_name(name) or _is_pronoun(name):
            drops["junk_entity"] += 1
            continue
        type_, bad = _entity_type(e.get("type"))
        drops["bad_entity_type"] += int(bad)
        if add_entity(name, type_) is None:
            drops["junk_entity"] += 1

    cand_by_key = {name_key(c.name): c for c in prep.candidates}

    def resolve(raw: Any) -> ExtractedEntity | str:
        name = normalise_name(str(raw or ""))
        if not name or _is_pronoun(name):
            return "pronoun_endpoint"
        key = name_key(name)
        if key in by_key:
            return by_key[key]
        cand = cand_by_key.get(key)
        if cand is not None:
            ent = add_entity(cand.name, cand.label)
            if ent is not None:
                return ent
        return "junk_endpoint"

    seen: set[tuple[str, str, str]] = set()
    raw_rels = item.get("relations") or []
    out.raw_relations = len(raw_rels)
    for r in raw_rels:
        if not isinstance(r, dict):
            drops["junk_endpoint"] += 1
            continue
        rtype, mapped = normalise_relation_type(r.get("type"))
        if rtype is None:
            drops["bad_type"] += 1
            continue
        drops["type_mapped"] += int(mapped)
        src, dst = resolve(r.get("from")), resolve(r.get("to"))
        bad = next((x for x in (src, dst) if isinstance(x, str)), None)
        if bad is not None:
            drops[str(bad)] += 1
            continue
        assert not isinstance(src, str) and not isinstance(dst, str)
        if src.id == dst.id:
            drops["self_loop"] += 1
            continue
        quote = re.sub(r"\s+", " ", str(r.get("quote") or "")).strip()
        if not quote:
            drops["no_quote"] += 1
            continue
        if not quote_in_text(quote, hay):
            drops["quote_unverified"] += 1
            continue
        rdate, ignored = parse_iso_date(r.get("date"))
        date_source = ""
        if v3:
            fields, hits = apply_relation_rules(
                rtype, src.name, src.type, dst.name, dst.type, quote
            )
            for h in hits:
                out.rule_hits[h] = out.rule_hits.get(h, 0) + 1
            if fields is None:
                continue
            rtype = fields.type
            if fields.from_name != src.name:
                src, dst = dst, src
            decision = decide_date(rdate, quote)
            if decision.hit:
                out.rule_hits[decision.hit] = out.rule_hits.get(decision.hit, 0) + 1
            ignored = ignored or (rdate is not None and decision.date is None)
            rdate, date_source = decision.date, decision.source
        elif rdate and rdate.endswith("-01-01") and "jan" not in quote.casefold():
            # A bare year padded to 1 January ("in 2011" -> 2011-01-01): not a stated day.
            rdate, ignored = None, True
        drops["bad_date"] += int(ignored)
        sig = (src.id, rtype, dst.id)
        if sig in seen:
            drops["duplicate_relation"] += 1
            continue
        if len(out.relations) >= MAX_RELATIONS_PER_ARTICLE:
            drops["over_cap"] += 1
            continue
        seen.add(sig)
        out.relations.append(
            ExtractedRelation(
                from_name=src.name,
                from_type=src.type,
                type=rtype,
                to_name=dst.name,
                to_type=dst.type,
                event_date=rdate or published,
                quote=quote,
                quote_verified=True,
                from_id=src.id,
                to_id=dst.id,
                date_from_text=rdate is not None,
                date_source=date_source,
            )
        )
    if v3:
        out.relations, n = drop_redundant_related(out.relations)
        if n:
            out.rule_hits["related_to_dropped"] = n
    return out


# --- calls ------------------------------------------------------------------------------------
def parse_reply(text: str, n: int) -> list[dict[str, Any]]:
    """Return the n article items in order, or raise ValueError when the reply does not fit."""
    data = json.loads(text)
    items = data["articles"]
    if not isinstance(items, list) or len(items) != n:
        raise ValueError(
            f"expected {n} articles, got {len(items) if isinstance(items, list) else '?'}"
        )
    by_index: dict[int, dict[str, Any]] = {}
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("article_index"), int):
            raise ValueError("an article item has no integer article_index")
        by_index[it["article_index"]] = it
    if set(by_index) != set(range(1, n + 1)):
        raise ValueError(f"article_index values are {sorted(by_index)}, expected 1..{n}")
    return [by_index[i] for i in range(1, n + 1)]


@dataclass
class _Cost:
    calls: float = 0.0
    tokens_in: float = 0.0
    tokens_out: float = 0.0
    seconds: float = 0.0
    all_cached: bool = True
    seen: bool = False
    model: str | None = None

    def add(self, result: Result, share: float) -> None:
        self.calls += result.calls * share
        self.tokens_in += result.tokens_in * share
        self.tokens_out += result.tokens_out * share
        self.seconds += result.seconds * share
        self.all_cached = self.all_cached and result.cache_hit
        self.seen = True
        self.model = result.model

    def add_failed_call(self, share: float) -> None:
        self.calls += share
        self.all_cached = False
        self.seen = True


def _shares(preps: Sequence[_Prep]) -> list[float]:
    sizes = [max(len(p.text), 1) for p in preps]
    total = sum(sizes)
    return [s / total for s in sizes]


def _apply_cost(ex: ArticleExtraction, cost: _Cost, packed_with: int) -> None:
    ex.calls = cost.calls
    ex.tokens_in = cost.tokens_in
    ex.tokens_out = cost.tokens_out
    ex.seconds = cost.seconds
    ex.cache_hit = cost.seen and cost.all_cached
    ex.model = cost.model
    ex.packed_with = packed_with


def _cache_scope(purpose: str) -> str | None:
    return "committed" if purpose == PURPOSE_BUILTIN else None


def _run_group(
    client: Any,
    group: list[_Prep],
    purpose: str,
    costs: dict[int, _Cost],
    rules_version: str = DEFAULT_RULES_VERSION,
) -> dict[int, ArticleExtraction] | None:
    """One call for the group. Returns results by url, or None when the reply is unusable."""
    shares = _shares(group)
    prompt = build_prompt(group)
    try:
        result = client.complete(
            prompt,
            purpose=purpose,
            role=ROLE,
            max_tokens=max_tokens_for(len(group)),
            temperature=0.0,
            json_schema=response_schema(len(group)),
            cache_scope=_cache_scope(purpose),
        )
    except LLMError:
        for p, s in zip(group, shares, strict=True):
            costs.setdefault(p.idx, _Cost()).add_failed_call(s)
        return None
    for p, s in zip(group, shares, strict=True):
        costs.setdefault(p.idx, _Cost()).add(result, s)
    try:
        items = parse_reply(result.text, len(group))
    except (ValueError, KeyError, TypeError):
        return None
    return {
        p.idx: validate_article(it, p, rules_version) for p, it in zip(group, items, strict=True)
    }


def _failed(prep: _Prep) -> ArticleExtraction:
    return ArticleExtraction(
        url=prep.article.url,
        title=prep.article.title,
        candidates=list(prep.candidates),
        truncated=prep.truncated,
        stock_calls_estimate=stock_calls_estimate(prep.article.body),
        failed=True,
        reason="llm_error",
        detail="the model reply was unusable after a repair and a per-article retry",
    )


def pack_groups(
    preps: Sequence[_Prep], pack: int, max_chars: int = MAX_CALL_CHARS
) -> list[list[_Prep]]:
    """Greedy packing in order: at most `pack` articles and `max_chars` characters per call."""
    groups: list[list[_Prep]] = []
    cur: list[_Prep] = []
    size = 0
    for p in preps:
        n = len(p.text)
        if cur and (len(cur) >= pack or size + n > max_chars):
            groups.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += n
    if cur:
        groups.append(cur)
    return groups


def analyse_articles(
    articles: Sequence[Article],
    *,
    client: Any | None = None,
    pack: int = DEFAULT_PACK,
    candidates: Callable[[str], list[Candidate]] = find_candidates,
    purpose: str = PURPOSE_USER,
    rules_version: str = DEFAULT_RULES_VERSION,
) -> list[ArticleExtraction]:
    """Extract entities and typed, quoted relations. Results follow the order of `articles`.

    `pack=1` sends one call per article (what user-added sources use). `purpose` is
    "builtin_extract" for the built-in workspace (committed cache) or "user_extract" (local).
    `rules_version` picks the validation rules: "v2" (default, what the built-in graph used) or
    "v3" (D-140). It is applied to the model's reply, so it never changes a cache key.
    """
    rules_version = check_rules_version(rules_version)
    if pack < 1:
        raise ValueError("pack must be at least 1")
    if client is None:
        from throughline.llm.client import get_default_client

        client = get_default_client()

    preps: list[_Prep] = []
    for i, a in enumerate(articles):
        text, truncated = truncate_text(a.body)
        preps.append(_Prep(a, text, truncated, candidates(text), i))

    results: dict[int, ArticleExtraction] = {}
    costs: dict[int, _Cost] = {}
    packed_with: dict[int, int] = {}
    for group in pack_groups(preps, pack):
        got = _run_group(client, group, purpose, costs, rules_version)
        if got is not None:
            results.update(got)
            for p in group:
                packed_with[p.idx] = len(group)
            continue
        if len(group) > 1:  # split the batch and retry per article
            for p in group:
                single = _run_group(client, [p], purpose, costs, rules_version)
                if single is not None:
                    results.update(single)
                    packed_with[p.idx] = 1
                else:
                    results[p.idx] = _failed(p)
                    packed_with[p.idx] = 1
        else:
            results[group[0].idx] = _failed(group[0])
            packed_with[group[0].idx] = 1

    out: list[ArticleExtraction] = []
    for p in preps:
        ex = results[p.idx]
        _apply_cost(ex, costs.get(p.idx, _Cost()), packed_with.get(p.idx, 1))
        out.append(ex)
    if rules_version == RULES_V3:
        guard_single_valued([e for e in out if not e.failed])
    return out
