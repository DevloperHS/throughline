"""The shipped replay cache matches the built-in workspace's example questions (D-210)."""

import json
from pathlib import Path

from throughline.workspaces import BUILTIN_ID, load_workspaces

DEMO = Path(__file__).resolve().parents[2] / "cache" / "demo"


def cards() -> list[dict]:
    return json.loads((DEMO / "examples.json").read_text(encoding="utf-8"))["answers"]


def test_shipped_cards_are_the_configured_examples_in_order():
    examples = load_workspaces()[BUILTIN_ID].examples
    assert [c["question"] for c in cards()] == [e.question for e in examples]


def test_shipped_showcases_answer_with_a_passing_citation_check():
    kinds = {}
    for c in cards():
        kinds[c["example"]["question_type"]] = c["state"]
        if c["state"] == "answered":
            assert c["citation_check"]["passed"] and c["answer"]
            assert c["evidence_urls"] and c["cost"]["model"] == "gemini-3.5-flash-lite"
    assert kinds["inference_query"] == "answered"
    assert kinds["comparison_query"] == "answered"
    # exactly one honest abstain, and it is the labelled off-topic one
    assert [t for t, s in kinds.items() if s != "answered"] == ["unanswerable_query"]


def test_shipped_cache_holds_the_stored_replies():
    replies = [p for p in DEMO.glob("*.json") if p.name != "examples.json"]
    assert len(replies) >= len(cards())
    for p in replies:
        assert json.loads(p.read_text(encoding="utf-8"))["text"]
