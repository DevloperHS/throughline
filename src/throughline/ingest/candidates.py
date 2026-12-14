"""Entity candidates from spaCy NER (SPEC 6.1 step 4).

spaCy proposes names only; the LLM decides what is real and how entities relate. Labels are
mapped to the graph's entity types, possessive and case variants are merged, and numbers, dates
and junk are dropped.
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from dataclasses import dataclass
from typing import Any

MODEL_NAME = "en_core_web_sm"
MAX_CANDIDATES = 40
MAX_NAME_CHARS = 80

# spaCy label -> our entity type. Labels not listed (DATE, TIME, MONEY, PERCENT, QUANTITY,
# CARDINAL, ORDINAL, LANGUAGE) are dropped.
LABEL_MAP: dict[str, str] = {
    "PERSON": "Person",
    "ORG": "Organization",
    "PRODUCT": "Product",
    "GPE": "Place",
    "LOC": "Place",
    "FAC": "Place",
    "LAW": "Law",
    "EVENT": "Event",
    "NORP": "Other",
    "WORK_OF_ART": "Other",
}

_POSSESSIVE = re.compile(r"(?:['’‘`]s|[’'])$", re.IGNORECASE)
_LEADING_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.IGNORECASE)
_SPACES = re.compile(r"\s+")
_EDGE_PUNCT = " \t\r\n\"'“”‘’()[]{},;:.-–—"
_PRONOUN_LIKE = {
    "he",
    "she",
    "it",
    "they",
    "them",
    "we",
    "you",
    "i",
    "his",
    "her",
    "its",
    "their",
    "this",
    "that",
    "these",
    "those",
    "who",
}


class CandidatesUnavailable(RuntimeError):
    """spaCy or its English model is not installed."""


@dataclass(frozen=True)
class Candidate:
    name: str
    label: str  # one of throughline.graph.schema.ENTITY_TYPES


def normalise_name(name: str) -> str:
    """Trim, drop a leading article and a trailing possessive, collapse whitespace."""
    out = _SPACES.sub(" ", name).strip(_EDGE_PUNCT)
    out = _POSSESSIVE.sub("", out).strip(_EDGE_PUNCT)
    out = _LEADING_ARTICLE.sub("", out).strip()
    return out


def name_key(name: str) -> str:
    """Key under which case and possessive variants collapse."""
    return normalise_name(name).casefold()


def is_junk_name(name: str) -> bool:
    if len(name) < 2 or len(name) > MAX_NAME_CHARS:
        return True
    if not any(ch.isalpha() for ch in name):
        return True  # numbers, dates written as digits, symbols
    return name.casefold() in _PRONOUN_LIKE


_nlp: Any = None
_nlp_lock = threading.Lock()


def get_nlp() -> Any:
    """Load the spaCy model once. Raises CandidatesUnavailable with install instructions."""
    global _nlp
    with _nlp_lock:
        if _nlp is None:
            try:
                import spacy
            except ImportError:
                raise CandidatesUnavailable(
                    'spaCy is not installed. Run: pip install -e ".[nlp]"'
                ) from None
            try:
                _nlp = spacy.load(
                    MODEL_NAME, disable=["tagger", "parser", "attribute_ruler", "lemmatizer"]
                )
            except OSError:
                raise CandidatesUnavailable(
                    f"spaCy model {MODEL_NAME} is not installed. "
                    f"Run: python -m spacy download {MODEL_NAME}"
                ) from None
            _nlp.max_length = max(_nlp.max_length, 2_000_000)
        return _nlp


def spacy_available() -> bool:
    try:
        get_nlp()
    except CandidatesUnavailable:
        return False
    return True


def candidates_from_entities(entities: list[tuple[str, str]]) -> list[Candidate]:
    """Map (text, spaCy label) pairs to deduplicated candidates, most frequent first."""
    counts: Counter[str] = Counter()
    names: dict[str, str] = {}
    labels: dict[str, Counter[str]] = {}
    order: dict[str, int] = {}
    for text, label in entities:
        etype = LABEL_MAP.get(label)
        if etype is None:
            continue
        name = normalise_name(text)
        if is_junk_name(name):
            continue
        key = name.casefold()
        counts[key] += 1
        # Keep the longest spelling seen (so "Alameda Research" wins over a clipped one).
        if key not in names or len(name) > len(names[key]):
            names[key] = name
        labels.setdefault(key, Counter())[etype] += 1
        order.setdefault(key, len(order))
    # A single word that is also part of a longer candidate ("Hill" next to "Faith Hill") is a
    # fragment of that name, not a separate entity.
    parts = {w for k in counts if " " in k for w in k.split()}
    ranked = sorted(
        (k for k in counts if " " in k or k not in parts), key=lambda k: (-counts[k], order[k])
    )
    return [Candidate(names[k], labels[k].most_common(1)[0][0]) for k in ranked[:MAX_CANDIDATES]]


def find_candidates(text: str) -> list[Candidate]:
    """Entity candidates for one article text. Loads the spaCy model on first use."""
    if not text.strip():
        return []
    doc = get_nlp()(text)
    return candidates_from_entities([(ent.text, ent.label_) for ent in doc.ents])
