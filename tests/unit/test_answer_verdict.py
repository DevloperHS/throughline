"""Verdict normaliser and `verdicts_differ` (D-008, V-03)."""

from __future__ import annotations

import pytest

from throughline.answer.verdict import (
    ABSTAIN,
    Verdict,
    compare_verdicts,
    is_abstain_text,
    strip_citations,
    verdict_from_answer,
    verdicts_differ,
)


@pytest.mark.parametrize(
    "text, kind, value",
    [
        ("Yes", "yes_no", "yes"),
        ("yes.", "yes_no", "yes"),
        ("YES, the article says so [1].", "yes_no", "yes"),
        ("  Yes. The report says X [1]; later Y [2].", "yes_no", "yes"),
        ("No", "yes_no", "no"),
        ("no [3]", "yes_no", "no"),
        ("No, they differ [1, 2].", "yes_no", "no"),
        ("True", "yes_no", "yes"),
        ("False.", "yes_no", "no"),
        ('"Yes."', "yes_no", "yes"),
        ("**Yes**, because [1].", "yes_no", "yes"),
        ("Before.", "before_after", "before"),
        ("After, by two days [1].", "before_after", "after"),
        ("Earlier [1]", "before_after", "before"),
        ("later", "before_after", "after"),
        ("OpenAI", "entity", "openai"),
        ("OpenAI [1].", "entity", "openai"),
        ("The Verge [2]", "entity", "verge"),
        ("  Sam Bankman-Fried.  ", "entity", "sam bankman-fried"),
        ('"Google"', "entity", "google"),
        ("Acme Corp, which acquired Beta Inc [1].", "entity", "acme corp"),
        ("OpenAI: founded in late 2015 [1].", "entity", "openai"),
        (
            "5,001 GitHub connections were affected [1].",
            "entity",
            "5,001 github connections were affected",
        ),
        (
            "More than 5,000 GitHub connections were affected [3, 4].",
            "text",
            "more than 5,000 github connections were affected",
        ),
        ("Insufficient information.", "abstain", "abstain"),
        ("insufficient information", "abstain", "abstain"),
        ("Insufficient information. [1]", "abstain", "abstain"),
        ("", "abstain", "abstain"),
        ("   ", "abstain", "abstain"),
    ],
)
def test_normalise(text, kind, value):
    assert verdict_from_answer(text) == Verdict(kind, value)


def test_long_sentence_is_text_not_entity():
    v = verdict_from_answer("Acme Corp acquired Beta Inc in a deal announced on Monday [1].")
    assert v.kind == "text" and v.value.startswith("acme corp acquired")


def test_introductory_phrase_is_not_an_entity():
    v = verdict_from_answer("In October, Acme Corp bought Beta Inc after a long negotiation [1].")
    assert v.kind == "text"


def test_abstained_flag_wins():
    assert verdict_from_answer("Yes", abstained=True) == ABSTAIN


def test_to_dict():
    assert verdict_from_answer("Yes").to_dict() == {"kind": "yes_no", "value": "yes"}


def test_strip_citations_and_abstain_text():
    assert strip_citations("A [1] b [2, 3] c[4][5].") == "A b c."
    assert is_abstain_text(' "Insufficient information." ')
    assert not is_abstain_text("Yes, there is insufficient information")


@pytest.mark.parametrize(
    "a, b, differ",
    [
        # wording-only changes do not count
        ("Yes", "yes.", False),
        ("Yes [1].", "Yes, because the other article says so [2].", False),
        ("No", "no, they are the same [1]", False),
        ("OpenAI", "openai [3].", False),
        ("The Verge", "Verge", False),
        ("Acme Corp, which acquired Beta Inc [1].", "Acme Corp [2]", False),
        # real changes
        ("Yes", "No", True),
        ("Before", "After", True),
        ("OpenAI", "Google", True),
        ("Yes", "OpenAI", True),
        ("Insufficient information.", "Yes [1]", True),
        ("Yes [1]", "Insufficient information.", True),
        ("Insufficient information.", "OpenAI", True),
        ("Insufficient information.", "Insufficient information.", False),
    ],
)
def test_verdicts_differ(a, b, differ):
    va, vb = verdict_from_answer(a), verdict_from_answer(b)
    assert verdicts_differ(va, vb) is differ
    assert verdicts_differ(vb, va) is differ  # symmetric


def test_verdicts_differ_accepts_dicts_and_none():
    assert not verdicts_differ({"kind": "yes_no", "value": "yes"}, Verdict("yes_no", "yes"))
    assert verdicts_differ({"kind": "yes_no", "value": "yes"}, {"kind": "yes_no", "value": "no"})
    assert verdicts_differ(None, {"kind": "entity", "value": "Google"})
    assert not verdicts_differ(None, ABSTAIN)
    # stored values are normalised again, so an old row with different case still matches
    assert not verdicts_differ(
        {"kind": "entity", "value": "The Verge."}, Verdict("entity", "verge")
    )


def test_numbers_with_thousands_separator_are_not_cut_at_the_comma():
    # "5,001" and "5,000" used to both collapse to "5", hiding a real change.
    a = verdict_from_answer("5,001 GitHub connections were affected [1].")
    b = verdict_from_answer("5,000 GitHub connections were affected [1].")
    assert a != b
    assert compare_verdicts(a, b) == "changed"
