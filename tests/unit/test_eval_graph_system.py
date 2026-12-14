"""Graph system adapter: eval purpose, gate off, budgets from config, uniform result."""

from __future__ import annotations

import asyncio

from throughline.answer.config import load_answer_config
from throughline.answer.types import Answer, CitationCheck, Cost
from throughline.eval.systems import graph as graph_system
from throughline.workspaces import load_workspaces


def test_graph_system_pins_eval_settings_and_maps_the_answer(monkeypatch):
    seen = {}

    async def fake_ask(workspace, question, **kw):
        seen.update(kw, workspace=workspace.id, question=question)
        return Answer(
            question=question,
            workspace_id=workspace.id,
            as_of=None,
            known_at=None,
            generated_at="now",
            state="answered",
            answer="Acme [1].",
            cost=Cost(
                calls=1,
                tokens_in=4100,
                tokens_out=12,
                seconds=14.0,
                llm_seconds=3.6,
                model="gemini-3.1-flash-lite",
                prompt_version="answer.v1",
            ),  # fmt: skip
            evidence_urls=["https://x.test/1"],
            citation_check=CitationCheck(True),
        )

    monkeypatch.setattr(graph_system, "ask", fake_ask)
    cfg = load_answer_config()
    ws = load_workspaces()["builtin_multihop"]
    system = graph_system.GraphSystem(ws, object(), object(), object(), purpose="eval", config=cfg)
    out = asyncio.run(system.answer("Who?"))
    assert seen["purpose"].startswith("eval") and seen["answerable_gate"] is False
    assert seen["context_budget_tokens"] == cfg.context_budget_tokens == 4000
    assert seen["retrieval_budget_tokens"] == cfg.retrieval_budget_tokens
    assert seen["workspace"] == "builtin_multihop"
    assert (out.text, out.state, out.abstained) == ("Acme [1].", "answered", False)
    assert (out.tokens_in, out.tokens_out, out.calls) == (4100, 12, 1)
    assert (out.seconds_llm, out.seconds_wall, out.cache_hit) == (3.6, 14.0, False)
    assert out.evidence_urls == ["https://x.test/1"] and out.model == "gemini-3.1-flash-lite"
