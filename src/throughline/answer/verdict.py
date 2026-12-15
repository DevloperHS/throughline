"""Normalised verdict of an answer, used to decide whether a watched answer changed (D-008).

``verdict_from_answer`` maps answer text to ``{kind, value}``:

- ``abstain``: no answer was given (``value`` is ``"abstain"``).
- ``yes_no``: the first word is yes/true or no/false (``"yes"`` or ``"no"``).
- ``before_after``: the first word is before/earlier or after/later (``"before"`` or ``"after"``).
- ``entity``: a short first sentence (6 words or fewer, 60 characters or fewer), or else the
  short name before its first comma or colon: lowercased, no citations, no surrounding
  punctuation or quotes, no leading article.
- ``text``: anything longer: the first sentence normalised the same way.

``verdicts_differ`` compares two verdicts: wording-only differences (case, citations, trailing
punctuation, the explanation after "Yes.") never count; abstain versus an answer always does.
``compare_verdicts`` adds the not-comparable case (D-170): two answers of different kinds
(for example yes/no against a named entity) are neither a change nor the same.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

ABSTAIN_SENTENCE = "Insufficient information."

_CITE_RE = re.compile(r"\s*\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]")
_YES = {"yes", "true"}
_NO = {"no", "false"}
_BEFORE = {"before", "earlier"}
_AFTER = {"after", "later"}
_ARTICLES = ("the ", "a ", "an ")
_QUOTES = "\"'`“”‘’*_ "
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n+")
_LEAD_INS = {
    "in", "on", "at", "by", "as", "per", "since", "while", "when", "according", "however",
    "although", "because", "during", "from", "for", "with", "both", "based", "overall",
}  # fmt: skip
_MAX_ENTITY_WORDS = 6
_MAX_ENTITY_CHARS = 60


@dataclass(frozen=True)
class Verdict:
    kind: str  # yes_no | entity | before_after | abstain | text
    value: str

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "value": self.value}


ABSTAIN = Verdict("abstain", "abstain")


def strip_citations(text: str) -> str:
    return _CITE_RE.sub("", text or "")


def is_abstain_text(text: str) -> bool:
    """True when the model said the evidence is insufficient (the exact sentence, case-blind)."""
    cleaned = strip_citations(text).strip().strip(_QUOTES).lower()
    return cleaned.startswith("insufficient information")


def _first_sentence(text: str) -> str:
    parts = _SENTENCE_END_RE.split(text.strip(), maxsplit=1)
    return parts[0].strip() if parts else ""


def _clean(text: str) -> str:
    text = strip_citations(text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    text = text.strip(_QUOTES)
    text = text.rstrip(".!?;:,").strip(_QUOTES)
    for article in _ARTICLES:
        if text.startswith(article) and len(text) > len(article):
            text = text[len(article) :]
            break
    return text.strip()


def _is_short(value: str) -> bool:
    return len(value.split()) <= _MAX_ENTITY_WORDS and len(value) <= _MAX_ENTITY_CHARS


def _first_word(text: str) -> str:
    m = re.match(r"\W*([A-Za-z']+)", strip_citations(text))
    return m.group(1).lower() if m else ""


def verdict_from_answer(answer: str | None, *, abstained: bool = False) -> Verdict:
    """Normalise an answer's text to a verdict (see the module docstring)."""
    if abstained or not (answer or "").strip() or is_abstain_text(answer or ""):
        return ABSTAIN
    first = _first_word(answer or "")
    if first in _YES:
        return Verdict("yes_no", "yes")
    if first in _NO:
        return Verdict("yes_no", "no")
    if first in _BEFORE:
        return Verdict("before_after", "before")
    if first in _AFTER:
        return Verdict("before_after", "after")
    sentence = _first_sentence(strip_citations(answer or ""))
    value = _clean(sentence)
    if not value:
        return ABSTAIN
    # "OpenAI, founded in late 2015 ..." : the name before the first comma or colon is the value,
    # unless the clause is an introductory phrase ("In October, ...").
    # A comma inside a number ("5,001") is not a clause break.
    parts = re.split(r"(?<!\d),|,(?!\d)|[:;]| - | \u2013 | \u2014 ", sentence, maxsplit=1)
    if len(parts) > 1:
        lead = _clean(parts[0])
        if lead and _is_short(lead) and lead.split()[0] not in _LEAD_INS:
            return Verdict("entity", lead)
    if _is_short(value):
        return Verdict("entity", value)
    return Verdict("text", value)


def _coerce(v: Verdict | dict[str, Any] | None) -> Verdict:
    if v is None:
        return ABSTAIN
    if isinstance(v, Verdict):
        return v
    kind = str(v.get("kind", "text"))
    value = str(v.get("value", ""))
    return Verdict(kind, "abstain" if kind == "abstain" else _clean(value))


def verdicts_differ(a: Verdict | dict[str, Any] | None, b: Verdict | dict[str, Any] | None) -> bool:
    """True when two verdicts are a real change (D-008), not a wording change."""
    va, vb = _coerce(a), _coerce(b)
    if (va.kind == "abstain") != (vb.kind == "abstain"):
        return True
    if va.kind == "abstain":
        return False
    return va.value != vb.value


SAME = "same"
CHANGED = "changed"
NOT_COMPARABLE = "not_comparable"


def compare_verdicts(a: Verdict | dict[str, Any] | None, b: Verdict | dict[str, Any] | None) -> str:
    """``changed``, ``same`` or ``not_comparable`` (D-170).

    Abstain against an answer is a change (D-008). Two answers of different kinds cannot be
    compared by value, so they are ``not_comparable`` and never a change. Same kind uses
    ``verdicts_differ``.
    """
    va, vb = _coerce(a), _coerce(b)
    if (va.kind == "abstain") != (vb.kind == "abstain"):
        return CHANGED
    if va.kind != vb.kind:
        return NOT_COMPARABLE
    return CHANGED if verdicts_differ(va, vb) else SAME
