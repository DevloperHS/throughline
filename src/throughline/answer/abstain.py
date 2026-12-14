"""The abstain state and its payload (SPEC 6.5).

A calm card: the reason, the question words the retrieved evidence never mentions
(``missing_terms``), and up to five closest articles labelled as related, not answering.
``missing`` is kept as an alias of ``missing_terms`` for older callers.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

REASON_NOT_ANSWERABLE = "not_answerable"  # check_answerable said the terms are not grounded
REASON_NO_EVIDENCE = "no_evidence"  # retrieval returned nothing usable (or nothing before as_of)
REASON_INSUFFICIENT = "insufficient_information"  # the model said the evidence cannot answer

MESSAGE = "Insufficient information in these sources."
MAX_RELATED = 5
MAX_MISSING = 8

_WORD_RE = re.compile(r"[a-z0-9][a-z0-9'\-]*")
STOPWORDS = frozenset(
    """a about after again all also am an and any are as at be because been before being between
    both but by can could did do does doing down during each few for from further had has have
    having he her here hers him his how i if in into is it its just me more most my no nor not of
    off on once only or other our out over own same she should so some such than that the their
    theirs them then there these they this those through to too under until up very was we were
    what when where which while who whom why will with would you your yours tell said say says
    according report reports reported news article articles""".split()
)


def content_words(text: str) -> list[str]:
    """Lowercase content words of ``text`` (stopwords and one-letter tokens dropped), in order."""
    out: list[str] = []
    for tok in _WORD_RE.findall((text or "").lower()):
        tok = tok.strip("'-")
        if tok.endswith("'s"):
            tok = tok[:-2]
        if len(tok) > 1 and tok not in STOPWORDS:
            out.append(tok)
    return list(dict.fromkeys(out))


def missing_terms(question: str, evidence_texts: Iterable[str]) -> list[str]:
    """Question content words that appear in none of the retrieved evidence texts."""
    seen = set(content_words(" ".join(t for t in evidence_texts if t)))
    return [w for w in content_words(question) if w not in seen][:MAX_MISSING]


def _related_item(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": r.get("title"),
        "outlet": r.get("outlet"),
        "url": r.get("url"),
        "published_at": r.get("published_at"),
    }


def build_abstain(
    reason: str,
    *,
    missing: Iterable[str] = (),
    related: Sequence[dict[str, Any]] = (),
    note: str | None = None,
    question: str | None = None,
    evidence_texts: Iterable[str] = (),
) -> dict[str, Any]:
    """Payload of an abstain card: why, which terms were missing, closest articles.

    ``missing_terms`` merges the terms given in ``missing`` with the question words absent from
    ``evidence_texts`` (when a question is supplied). ``related`` is capped at five.
    """
    terms = list(missing)
    if question:
        terms += missing_terms(question, evidence_texts)
    terms = [m for m in dict.fromkeys(terms) if m][:MAX_MISSING]
    rel: list[dict[str, Any]] = []
    seen: set[Any] = set()
    for r in related:
        key = r.get("url") or r.get("title")
        if key in seen:
            continue
        seen.add(key)
        rel.append(_related_item(r))
        if len(rel) >= MAX_RELATED:
            break
    return {
        "reason": reason,
        "message": MESSAGE,
        "missing_terms": terms,
        "missing": list(terms),
        "related": rel,
        "note": note,
    }
