"""Scorer table tests with real-looking gold and answer pairs (N-02)."""

from __future__ import annotations

import pytest

from throughline.eval.scoring import entity_match, polarity, score, tokens

CMP, INF, TMP, NUL = "comparison_query", "inference_query", "temporal_query", "null_query"


@pytest.mark.parametrize(
    ("qtype", "gold", "answer", "expected"),
    [
        # yes / no
        (CMP, "Yes", "Yes, both reports describe the layoffs [1, 2].", True),
        (CMP, "Yes", "No, the reports differ [1].", False),
        (CMP, "no", "Yes, they agree [1].", False),
        (
            CMP,
            "no",
            "No. The first article is about layoffs and the second about a launch [2].",
            True,
        ),
        (CMP, "No", "no, they do not [1]", True),
        (TMP, "Yes", "yes", True),
        (CMP, "True", "Yes, the article says so [1].", True),
        (CMP, "Yes", "The Verge reported it on 2023-10-01 [1] and CNN on 2023-10-04 [2].", False),
        (CMP, "Yes", "**Yes**, the same [1].", True),
        (CMP, "Yes", '"Yes", same [1].', True),
        # polarity words in the gold
        (CMP, "Agree", "Yes, they agree [1].", True),
        (CMP, "Agree", "No, they disagree [1].", False),
        (CMP, "Different", "No, they differ [1].", True),
        (CMP, "Different", "Yes [1].", False),
        (TMP, "Consistent", "Yes, consistent [1].", True),
        (TMP, "Inconsistent", "They are inconsistent [1].", True),
        (CMP, "Different aspects", "No, they focus on different aspects [1].", True),
        # entities
        (INF, "OpenAI", "OpenAI, founded in late 2015 [1].", True),
        (INF, "OpenAI", "openai [2]", True),
        (INF, "Sam Bankman-Fried", "Sam Bankman-Fried, the FTX founder [1].", True),
        (INF, "Sam Bankman-Fried", "Sam Bankman Fried [1]", True),
        (INF, "Sam Bankman-Fried", "Bankman-Fried, the founder [1]", True),
        (INF, "Google.", "Google, which announced it [3].", True),
        (INF, "The Federal Reserve", "Federal Reserve, in its statement [1].", True),
        (
            INF,
            "The All Blacks (New Zealand national rugby team)",
            "The All Blacks, who won [1].",
            True,
        ),
        (INF, "Will Smith and Jada Pinkett Smith", "Will Smith [1].", False),
        (INF, "Will Smith and Jada Pinkett Smith", "Will Smith and Jada Pinkett Smith [1].", True),
        (INF, "Google", "Apple, which launched the phone [1].", False),
        (INF, "Sam Altman", "Sam [1]", False),
        (INF, "Apple", "Pineapple Holdings [1]", False),
        (TMP, "TechCrunch", "TechCrunch reported it first [2].", True),
        (TMP, "Before", "Yes [1]", False),
        # null: correct only on abstain
        (NUL, "Insufficient information.", "Insufficient information.", True),
        (NUL, "Insufficient information.", "Insufficient information", True),
        (NUL, "Insufficient information.", "Yes, the CEO resigned [1].", False),
        (NUL, "Insufficient information.", "", False),
    ],
)
def test_score_table(qtype, gold, answer, expected):
    assert score(qtype, gold, answer).correct is expected


def test_abstain_and_state_rules():
    assert score(NUL, "Insufficient information.", "", abstained=True, state="abstain").correct
    assert not score(CMP, "Yes", "", abstained=True, state="abstain").correct
    assert not score(INF, "OpenAI", "", abstained=True, state="abstain").correct
    assert not score(NUL, "Insufficient information.", "", abstained=True, state="error").correct
    assert not score(CMP, "Yes", "Yes [1]", state="error").correct
    assert score(CMP, "Yes", "Yes [1]").reason == "polarity"
    assert score(INF, "X", "").reason == "empty"


def test_normalisation_helpers():
    assert tokens("The All Blacks (New Zealand rugby)", drop_parenthetical=True) == [
        "all",
        "blacks",
    ]
    assert tokens("Yes [1, 3].") == ["yes"]
    assert polarity("No, but [2]") == "no" and polarity("Both") is None
    assert entity_match("OpenAI", "It is OpenAI.")
    assert not entity_match("", "anything")
