"""Extraction validation rules, versioned (D-140).

``v2`` is the behaviour the built-in graph and the committed benchmark cache were produced with.
It must never change: the built-in ingest always passes ``"v2"`` so a replay over
``cache/eval/`` gives the same 1,908 kept relations. ``v3`` adds the checks found by the hand
spot-check in ``docs/extraction-spot-check.md`` and applies to user workspaces only
(``config/ingest.toml``, ``[extraction] rules_version``).

v3 works on one validated relation at a time (``apply_relation_rules``), on the relations of one
article (``drop_redundant_related``) and on a run of articles (``guard_single_valued``). Nothing
here calls a model.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from throughline.ingest.analyse import ArticleExtraction, ExtractedRelation

RULES_V2 = "v2"
RULES_V3 = "v3"
RULES_VERSIONS = (RULES_V2, RULES_V3)
BUILTIN_RULES_VERSION = RULES_V2  # the built-in ingest never uses anything else (D-140)
DEFAULT_RULES_VERSION = RULES_V2

# Rule hit names (counted per article in ``ArticleExtraction.rule_hits``).
CEO_DEMOTED = "ceo_demoted_to_works_at"
CEO_SWAPPED = "direction_swapped"
FORMER_DROPPED = "former_role_dropped"
ANNOUNCED_RETYPED = "announced_retyped_works_at"
ANNOUNCED_DROPPED = "announced_dropped"
RELATED_DROPPED = "related_to_dropped"
DATE_MONTH_ONLY = "date_month_only_to_article_date"
DATE_YEAR_ONLY = "date_year_only_removed"
SUPERSEDE_GUARD = "supersede_guard_dropped"


def check_rules_version(version: str) -> str:
    v = str(version).strip().casefold()
    if v not in RULES_VERSIONS:
        raise ValueError(f"unknown rules_version {version!r}; use one of {RULES_VERSIONS}")
    return v


# --- patterns ---------------------------------------------------------------------------------
_CEO_RE = re.compile(r"\b(?:ceo|chief\s+executive)\b", re.IGNORECASE)
_FORMER_RE = re.compile(r"\b(?:former|formerly|previously|used\s+to)\b|\bex-(?=\w)", re.IGNORECASE)
_PLAYS_FOR_RE = re.compile(
    r"\b(?:plays?|played|playing)\s+for\b|\bjoin(?:s|ed|ing)?\b|\bsign(?:s|ed|ing)\s+with\b",
    re.IGNORECASE,
)

_MONTH_ALT = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_MONTH_WORD_RE = re.compile(rf"\b{_MONTH_ALT}\b\.?", re.IGNORECASE)
# An explicit first day: "1 August", "1st of August", "August 1", "Aug. 1st", or an ISO / numeric
# date ending in 01.
_DAY_ONE_RE = re.compile(
    rf"\b0?1(?:st)?\s+(?:of\s+)?{_MONTH_ALT}\b|\b{_MONTH_ALT}\b\.?\s+0?1(?:st)?(?!\d)|"
    r"\b\d{4}-\d{2}-01\b|\b0?1[/.]\d{1,2}[/.]\d{4}\b|\b\d{1,2}[/.]0?1[/.]\d{4}\b",
    re.IGNORECASE,
)
_STOP_TOKENS = {"the", "inc", "ltd", "llc", "corp", "and", "of", "for", "co", "group"}
_PHRASE_BREAK = re.compile(r"[,;:.()]")
_NON_ALNUM = re.compile(r"[^\w]+", re.UNICODE)


def has_ceo_wording(quote: str) -> bool:
    return bool(_CEO_RE.search(quote))


def _name_tokens(name: str) -> list[str]:
    toks = [t for t in _NON_ALNUM.split(name.casefold()) if len(t) >= 3]
    return [t for t in toks if t not in _STOP_TOKENS]


def _token_positions(text: str, name: str) -> list[tuple[int, int]]:
    """Where the name occurs. The whole name when the text has it, else its distinctive words
    ("Judge Business School" must not count as "Awa Business School")."""
    low = text.casefold()
    whole = [m.span() for m in re.finditer(rf"\b{re.escape(name.casefold())}\b", low)]
    if whole:
        return whole
    spans: list[tuple[int, int]] = []
    for tok in _name_tokens(name):
        spans.extend(m.span() for m in re.finditer(rf"\b{re.escape(tok)}\b", low))
    return spans


def _binds(quote: str, after: int, name: str, limit: int) -> bool:
    for start, _ in _token_positions(quote, name):
        if after <= start <= after + limit and not _PHRASE_BREAK.search(quote[after:start]):
            return True
    return False


def marks_former_role(quote: str, subject: str, obj: str) -> bool:
    """True when "former"/"ex-"/"previously"/"used to" binds to this role.

    The marker has to sit in the same phrase as the object ("former McKinsey consultant",
    "formerly of McKinsey": within 50 characters, no comma or full stop between) or as the subject
    ("former CEO Jack Smith": within 40). A "former" that describes something else, as in
    "Luhnow, former McKinsey consultant, is manager of the Astros", does not count.
    """
    obj_in_quote = bool(_token_positions(quote, obj))
    for m in _FORMER_RE.finditer(quote):
        if _binds(quote, m.end(), obj, 50):
            return True
        # "former CEO Jack Smith said": the subject binds only when the object is not in the
        # quote at all. "Former Wikimedia CEO Katherine Maher has been appointed CEO of Web
        # Summit" is a current role at Web Summit (found by the spot-check of 10 changes).
        if not obj_in_quote and _binds(quote, m.end(), subject, 40):
            return True
    return False


def supports_plays_for(quote: str) -> bool:
    return bool(_PLAYS_FOR_RE.search(quote))


@dataclass(frozen=True)
class DateDecision:
    date: str | None  # the date to keep, None to fall back to the article date
    source: str  # text | article | article_month_only
    hit: str | None = None


def decide_date(rdate: str | None, quote: str) -> DateDecision:
    """Keep a date only at the precision the quote supports.

    * a date on the 1st that is a bare year ("in 2011" -> 2011-01-01) or a month mention
      ("announced in August" -> 08-01) is not a stated day: use the article date instead;
    * a month word only counts as a word ("Mojang" does not contain the month "jan").
    """
    if not rdate:
        return DateDecision(None, "article")
    if not rdate.endswith("-01"):
        return DateDecision(rdate, "text")
    if _DAY_ONE_RE.search(quote):
        return DateDecision(rdate, "text")
    if _MONTH_WORD_RE.search(quote):
        return DateDecision(None, "article_month_only", DATE_MONTH_ONLY)
    return DateDecision(None, "article", DATE_YEAR_ONLY if rdate.endswith("-01-01") else None)


# --- per relation -----------------------------------------------------------------------------
@dataclass
class RelationFields:
    type: str
    from_name: str
    from_type: str
    to_name: str
    to_type: str


def apply_relation_rules(
    rtype: str,
    from_name: str,
    from_type: str,
    to_name: str,
    to_type: str,
    quote: str,
) -> tuple[RelationFields | None, list[str]]:
    """Retype, swap or drop one relation. Returns (fields or None when dropped, hits)."""
    hits: list[str] = []
    f = RelationFields(rtype, from_name, from_type, to_name, to_type)

    # (3) ANNOUNCED with a Person/Organization object
    if f.type == "ANNOUNCED" and f.to_type in ("Person", "Organization"):
        if f.from_type == "Person" and f.to_type == "Organization" and supports_plays_for(quote):
            f.type = "WORKS_AT"
            hits.append(ANNOUNCED_RETYPED)
        else:
            return None, [ANNOUNCED_DROPPED]

    # (1) CEO_OF: direction first, then wording
    if f.type == "CEO_OF":
        if f.from_type == "Organization" and f.to_type == "Person":
            f.from_name, f.to_name = f.to_name, f.from_name
            f.from_type, f.to_type = f.to_type, f.from_type
            hits.append(CEO_SWAPPED)
        if not has_ceo_wording(quote):
            f.type = "WORKS_AT"
            hits.append(CEO_DEMOTED)
    elif f.type == "WORKS_AT" and f.from_type == "Organization" and f.to_type == "Person":
        f.from_name, f.to_name = f.to_name, f.from_name
        f.from_type, f.to_type = f.to_type, f.from_type
        hits.append(CEO_SWAPPED)

    # (2) former roles are not current facts
    if f.type in ("WORKS_AT", "CEO_OF") and marks_former_role(quote, f.from_name, f.to_name):
        return None, [*hits, FORMER_DROPPED]
    return f, hits


def drop_redundant_related(
    relations: Sequence[ExtractedRelation],
) -> tuple[list[ExtractedRelation], int]:
    """Drop RELATED_TO when the same entity pair has a specific relation in the same article."""
    specific = {frozenset((r.from_id, r.to_id)) for r in relations if r.type != "RELATED_TO"}
    kept = [
        r
        for r in relations
        if not (r.type == "RELATED_TO" and frozenset((r.from_id, r.to_id)) in specific)
    ]
    return kept, len(relations) - len(kept)


def _single_key(rel: ExtractedRelation) -> tuple[str, str] | None:
    if rel.type == "WORKS_AT":
        return ("WORKS_AT", rel.from_id)
    if rel.type == "CEO_OF":
        return ("CEO_OF", rel.to_id)
    return None


def guard_single_valued(extractions: Sequence[ArticleExtraction]) -> int:
    """Keep a relation dated only by its article's publication date from superseding a
    single-valued fact (WORKS_AT per person, CEO_OF per organization) that has a date taken from
    the text. Works over the extractions it is given (one call's articles, or a whole corpus).
    Returns the number of relations dropped; the extractions are changed in place."""
    text_dated: set[tuple[str, str]] = set()
    for ex in extractions:
        for r in ex.relations:
            key = _single_key(r)
            if key and r.date_from_text:
                text_dated.add(key)
    dropped = 0
    for ex in extractions:
        kept: list[ExtractedRelation] = []
        for r in ex.relations:
            key = _single_key(r)
            if key and key in text_dated and not r.date_from_text:
                dropped += 1
                ex.rule_hits[SUPERSEDE_GUARD] = ex.rule_hits.get(SUPERSEDE_GUARD, 0) + 1
                continue
            kept.append(r)
        ex.relations = kept
    return dropped
