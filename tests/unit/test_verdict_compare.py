"""compare_verdicts (D-170): changed only when comparable and different, or abstain flips."""

import pytest

from throughline.answer.verdict import (
    CHANGED,
    NOT_COMPARABLE,
    SAME,
    compare_verdicts,
    verdict_from_answer,
)


def v(text):
    return verdict_from_answer(text)


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("No. He was fired [1].", "Sam Altman [2].", NOT_COMPARABLE),  # yes/no -> entity
        ("Sam Altman [1].", "Yes. He returned [2].", NOT_COMPARABLE),  # entity -> yes/no
        (
            "OpenAI fired Sam Altman as chief executive after the board lost confidence [1].",
            "Yes. He returned [2].",
            NOT_COMPARABLE,
        ),  # text -> yes/no
        ("Insufficient information.", "Yes. He returned [1].", CHANGED),  # abstain -> yes/no
        ("Insufficient information.", "Sam Altman [1].", CHANGED),  # abstain -> entity
        ("No. He was fired [1].", "Insufficient information.", CHANGED),  # answer -> abstain
        ("Insufficient information.", "Insufficient information.", SAME),
        ("No. He was fired [1].", "No, he is not the chief executive [2].", SAME),  # wording only
        ("No. He was fired [1].", "Yes. He returned [2].", CHANGED),  # true flip
        ("Sam Altman [1].", "Mira Murati [2].", CHANGED),
    ],
)
def test_compare(old, new, expected):
    assert compare_verdicts(v(old), v(new)) == expected


def test_missing_verdicts_count_as_abstain():
    assert compare_verdicts(None, v("Yes [1].")) == CHANGED
    assert compare_verdicts(None, None) == SAME
