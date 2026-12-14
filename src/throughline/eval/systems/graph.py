"""The graph system: ``throughline.answer.pipeline.ask`` on the built-in workspace (D-072).

Eval purpose (prefix ``eval``) means the pinned model, no fallback and the committed cache. The
answerable gate is off (D-048) and the retrieval budget comes from ``config/answer.toml``.
"""

from __future__ import annotations

from typing import Any

from throughline.answer.config import AnswerConfig, load_answer_config
from throughline.answer.pipeline import ask
from throughline.answer.types import STATE_ABSTAIN, STATE_ERROR, Answer
from throughline.eval.types import STATE_ANSWERED, SystemAnswer
from throughline.workspaces import Workspace


def to_system_answer(ans: Answer) -> SystemAnswer:
    state = {STATE_ABSTAIN: STATE_ABSTAIN, STATE_ERROR: STATE_ERROR}.get(ans.state, STATE_ANSWERED)
    c = ans.cost
    return SystemAnswer(
        text=ans.answer or "",
        abstained=ans.state == STATE_ABSTAIN,
        state=state,
        tokens_in=c.tokens_in,
        tokens_out=c.tokens_out,
        seconds_llm=c.llm_seconds,
        seconds_wall=c.seconds,
        calls=c.calls,
        cache_hit=c.cache_hit,
        evidence_urls=list(ans.evidence_urls),
        model=c.model or "",
        prompt_version=c.prompt_version or "",
        error=ans.error or "",
        extra={"context": dict(ans.context), "citation_passed": ans.citation_check.passed},
    )


class GraphSystem:
    name = "graph"

    def __init__(
        self,
        workspace: Workspace,
        graph: Any,
        catalog: Any,
        client: Any,
        *,
        purpose: str = "eval",
        config: AnswerConfig | None = None,
    ) -> None:
        self.workspace = workspace
        self.graph = graph
        self.catalog = catalog
        self.client = client
        self.purpose = purpose
        self.config = config or load_answer_config()

    async def answer(self, question: str) -> SystemAnswer:
        cfg = self.config
        ans = await ask(
            self.workspace,
            question,
            graph=self.graph,
            catalog=self.catalog,
            client=self.client,
            purpose=self.purpose,
            config=cfg,
            context_budget_tokens=cfg.context_budget_tokens,
            retrieval_budget_tokens=cfg.retrieval_budget_tokens,
            k=cfg.k,
            answerable_gate=False,
        )
        return to_system_answer(ans)
