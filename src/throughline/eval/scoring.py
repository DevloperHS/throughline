"""Score an answer against the MultiHop-RAG gold answer (SPEC 10, D-071).

What the data holds (counted over the 2,556 questions):

- ``null_query`` (301): gold is always "Insufficient information.".
- ``comparison_query`` (856) and ``temporal_query`` (583): mostly Yes/No in several spellings
  (Yes, no, True, No, ...) and a few polarity words (Agree, Similar, Align, Same, Consistent,
  Different, Contradictory, Inconsistent, ...). A handful of temporal golds are entities
  (an outlet name) or a comparison word (Before, Larger, Smaller, Both, Win, Change).
- ``inference_query`` (816): an entity name, sometimes with a trailing period or a parenthetical
  ("The All Blacks (New Zealand national rugby team)", "Google.").

Rules, in order (the first that applies decides):

1. ``state`` error never counts as correct.
2. Null gold: correct only when the system abstained (state ``abstain``, or the exact phrase
   "Insufficient information."). Any answer to a null question is wrong.
3. Any other gold: an abstain is wrong.
4. Polarity gold (comparison and temporal questions whose gold starts with a polarity word):
   the answer's first word must be yes/true (gold Yes, True, Agree, Similar, Align(ed), Same,
   Consistent, Consistently, Consistency, Agreement) or no/false (gold No, Different,
   Contradictory, Inconsistent, ...). "No, ..." against gold Yes is wrong. When the answer does
   not start with yes/no/true/false, a gold other than plain yes/no/true/false still matches if
   its phrase appears whole in the answer ("They are different").
5. Entity gold (everything else): the normalised gold phrase must appear as a whole token
   sequence in the normalised answer; or, the other way round, the answer's head (the text before
   its first comma, colon, semicolon or full stop, 1 to 6 words, at least 4 characters) appears
   whole inside the gold phrase (surname for a full name).

Normalisation: citations like ``[2]`` or ``[1, 3]`` removed, markdown marks removed, lowercase,
apostrophes dropped, every other punctuation mark (including hyphens) turned into a space, a
parenthetical removed from the gold, a leading "the", "a" or "an" dropped.

Known strictness: a question whose gold is a comparison word (Before, Larger, Smaller) is scored
as an entity match, and the answer prompt asks the model to state the two facts instead of that
word, so those few (under 0.5%) are mostly wrong for both systems alike. Nothing is hand-tuned.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from throughline.answer.verdict import ABSTAIN_SENTENCE, is_abstain_text

NULL_TYPE = "null_query"
POLARITY_TYPES = ("comparison_query", "temporal_query")

YES_WORDS = {"yes", "true"}
NO_WORDS = {"no", "false"}
# gold words (first word) that carry a polarity, by class
GOLD_YES = YES_WORDS | {
    "agree", "agrees", "agreed", "agreement", "align", "aligned", "similar", "same",
    "consistent", "consistently", "consistency",
}  # fmt: skip
GOLD_NO = NO_WORDS | {
    "different", "differ", "contradictory", "inconsistent", "disagree", "disagreement",
}  # fmt: skip
_PLAIN_POLARITY = YES_WORDS | NO_WORDS

_CITE_RE = re.compile(r"\[\s*\d+(?:\s*[,;\-–]\s*\d+)*\s*\]")
_PAREN_RE = re.compile(r"\([^)]*\)")
_MARK_RE = re.compile(r"[*_`#>]+")
_APOS_RE = re.compile(r"[’‘'`]")
_NONWORD_RE = re.compile(r"[^0-9a-z]+")
_HEAD_SPLIT_RE = re.compile(r"[,;:]|\.\s|\.$|\s[-–—]\s")
_ARTICLES = {"the", "a", "an"}
_MAX_HEAD_WORDS = 6
_MIN_HEAD_CHARS = 4


@dataclass(frozen=True)
class Score:
    correct: bool
    reason: str  # short machine-readable cause, e.g. "yes_no", "entity", "abstain_on_null"


def strip_citations(text: str) -> str:
    return _CITE_RE.sub(" ", text or "")


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def tokens(text: str, *, drop_parenthetical: bool = False) -> list[str]:
    """Normalised word tokens (see module docstring); a leading article is dropped."""
    text = strip_citations(text or "")
    if drop_parenthetical:
        text = _PAREN_RE.sub(" ", text)
    text = _APOS_RE.sub("", _fold(_MARK_RE.sub(" ", text)).lower())
    words = [w for w in _NONWORD_RE.split(text) if w]
    while words and words[0] in _ARTICLES:
        words = words[1:]
    return words


def _contains(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    if n == 0 or n > len(haystack):
        return False
    return any(haystack[i : i + n] == needle for i in range(len(haystack) - n + 1))


def _head_tokens(answer: str) -> list[str]:
    text = strip_citations(answer or "").strip()
    head = _HEAD_SPLIT_RE.split(_MARK_RE.sub(" ", text), maxsplit=1)[0]
    return tokens(head)


def polarity(text: str) -> str | None:
    """``"yes"``, ``"no"`` or ``None``: decided by the first word of the answer only."""
    words = tokens(text)
    if not words:
        return None
    if words[0] in YES_WORDS:
        return "yes"
    if words[0] in NO_WORDS:
        return "no"
    return None


def gold_polarity(gold: str) -> str | None:
    """The polarity class of a gold answer from its first word, or ``None`` for an entity."""
    words = tokens(gold)
    if not words:
        return None
    if words[0] in GOLD_YES:
        return "yes"
    if words[0] in GOLD_NO:
        return "no"
    return None


def is_abstain_answer(text: str | None, abstained: bool = False) -> bool:
    return bool(abstained) or is_abstain_text(text or "")


def entity_match(gold: str, answer: str) -> bool:
    g = tokens(gold, drop_parenthetical=True)
    a = tokens(answer)
    if not g or not a:
        return False
    if _contains(a, g):
        return True
    head = _head_tokens(answer)
    if "and" in g:  # a pair of names needs both; a half answer is wrong
        return False
    if 1 <= len(head) <= _MAX_HEAD_WORDS and len(" ".join(head)) >= _MIN_HEAD_CHARS:
        return _contains(g, head)
    return False


def score(
    question_type: str,
    gold: str,
    answer: str | None,
    *,
    abstained: bool = False,
    state: str = "answered",
) -> Score:
    """Score one answer. ``answer`` may be ``None`` or empty when the system abstained."""
    if state == "error":
        return Score(False, "error")
    gave_up = is_abstain_answer(answer, abstained) or state == "abstain"
    if question_type == NULL_TYPE or is_abstain_text(gold or ""):
        return Score(gave_up, "abstain_on_null" if gave_up else "answered_null")
    if gave_up:
        return Score(False, "abstain_on_answerable")
    text = answer or ""
    if not text.strip():
        return Score(False, "empty")
    want = gold_polarity(gold) if question_type in POLARITY_TYPES else None
    if want is not None:
        got = polarity(text)
        if got is not None:
            return Score(got == want, "polarity")
        gold_words = tokens(gold)
        if gold_words and gold_words[0] not in _PLAIN_POLARITY and entity_match(gold, text):
            return Score(True, "polarity_word")
        return Score(False, "no_polarity")
    return Score(entity_match(gold, text), "entity")


__all__ = ["ABSTAIN_SENTENCE", "Score", "entity_match", "polarity", "score", "tokens"]
