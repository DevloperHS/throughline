"""Typed loader for ``config/answer.toml`` (passed to ``ask`` explicitly so eval can pin it)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = ROOT / "config" / "answer.toml"


@dataclass(frozen=True)
class Price:
    input_per_million: float
    output_per_million: float


@dataclass(frozen=True)
class AnswerConfig:
    prompt_version: str = "answer.v1"
    role: str = "answer"
    max_output_tokens: int = 120
    temperature: float = 0.0
    k: int = 20
    depth: int = 3
    retrieval_budget_tokens: int = 6000
    answerable_gate: bool = False  # run check_answerable and abstain on not_answerable
    context_budget_tokens: int = 4000
    rerank: str | None = "lexical"  # None or "off", "lexical", "embeddings"
    kinds: tuple[str, ...] = ("passage", "relation")
    path_max_nodes: int = 8
    related_titles: int = 3
    prices: dict[str, Price] = field(default_factory=dict)

    def list_price(self, model: str, tokens_in: int, tokens_out: int) -> float | None:
        """List-price equivalent in USD, or ``None`` when no price is configured for the model."""
        price = self.prices.get(model)
        if price is None:
            return None
        return round(
            tokens_in * price.input_per_million / 1e6 + tokens_out * price.output_per_million / 1e6,
            6,
        )


def load_answer_config(path: Path | str | None = None) -> AnswerConfig:
    raw = tomllib.loads(Path(path or DEFAULT_CONFIG).read_text(encoding="utf-8"))
    a, r = raw.get("answer", {}), raw.get("retrieval", {})
    prices = {
        model: Price(float(p["input_per_million"]), float(p["output_per_million"]))
        for model, p in raw.get("price", {}).items()
    }
    defaults = AnswerConfig()
    rerank = r.get("rerank", defaults.rerank)
    return AnswerConfig(
        prompt_version=a.get("prompt_version", defaults.prompt_version),
        role=a.get("role", defaults.role),
        max_output_tokens=int(a.get("max_output_tokens", defaults.max_output_tokens)),
        temperature=float(a.get("temperature", defaults.temperature)),
        answerable_gate=bool(raw.get("answerable", {}).get("gate", defaults.answerable_gate)),
        k=int(r.get("k", defaults.k)),
        depth=int(r.get("depth", defaults.depth)),
        retrieval_budget_tokens=int(
            r.get("retrieval_budget_tokens", defaults.retrieval_budget_tokens)
        ),
        context_budget_tokens=int(r.get("context_budget_tokens", defaults.context_budget_tokens)),
        rerank=None if rerank in (None, "", "off") else str(rerank),
        kinds=tuple(r.get("kinds", defaults.kinds)),
        path_max_nodes=int(raw.get("path", {}).get("max_nodes", defaults.path_max_nodes)),
        related_titles=int(raw.get("abstain", {}).get("related_titles", defaults.related_titles)),
        prices=prices,
    )
