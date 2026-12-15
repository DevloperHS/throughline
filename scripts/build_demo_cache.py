"""Build ``cache/demo/``: real stored replies for the built-in workspace's three example questions.

Usage: ``python scripts/build_demo_cache.py --graph <graph.sqlite> [--max-calls 12]``

Runs the real ask pipeline (``throughline.answer.ask``) over the SQLite graph the hosted copy
retrieves from, with the real client pinned to ``gemini-3.5-flash-lite`` and a hard cap on
provider calls. Replies land in ``cache/demo/`` in the normal cache format (one JSON file per
call, keyed by the prompt), so a hosted copy with no key finds them by hashing the same prompt.
``cache/demo/examples.json`` keeps each example's answer card for the docs and tests.

This is the only script that spends model calls for the hosted demo. It needs ``GEMINI_API_KEY``
in the environment or ``.env``. Re-running costs nothing: cached replies are reused.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from throughline.answer import ask
from throughline.answer.catalog import CorpusCatalog
from throughline.graph import open_graph
from throughline.graph.store import GraphConfig
from throughline.llm.cache import DiskCache
from throughline.llm.client import build_default_client
from throughline.llm.types import LLMError
from throughline.workspaces import BUILTIN_ID, load_workspaces

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gemini-3.5-flash-lite"


class Pinned:
    """Forces one model (no fallback chain) and delegates everything else."""

    def __init__(self, inner: Any, model: str) -> None:
        self._inner, self.model = inner, model

    def complete(self, prompt: str, **kw: Any) -> Any:
        kw.pop("model", None)
        return self._inner.complete(prompt, model=self.model, **kw)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def capped(client: Any, limit: int) -> dict[str, int]:
    """Make the real provider raise after ``limit`` calls. Returns the live counter."""
    count = {"calls": 0}
    for provider in client.providers.values():
        real = provider.generate

        def guarded(*a: Any, _real: Any = real, **k: Any) -> Any:
            if count["calls"] >= limit:
                raise LLMError(f"demo cache build: call cap of {limit} reached")
            count["calls"] += 1
            return _real(*a, **k)

        provider.generate = guarded  # type: ignore[method-assign]
    return count


async def run(args: argparse.Namespace) -> int:
    os.environ["THROUGHLINE_GRAPH_SQLITE_PATH"] = str(args.graph)
    ws = load_workspaces()[BUILTIN_ID]
    client = build_default_client()
    client.cache = DiskCache(ROOT / "cache" / "eval", args.out)
    counter = capped(client, args.max_calls)
    pinned = Pinned(client, MODEL)
    cards: list[dict[str, Any]] = []
    async with open_graph(ws.namespace, backend="sqlite", config=GraphConfig.from_env()) as graph:
        for ex in ws.examples:
            answer = await ask(
                ws,
                ex.question,
                graph=graph,
                catalog=CorpusCatalog(),
                client=pinned,
                as_of=None,
                config=None,
                answerable_gate=None,
            )
            card = answer.to_dict()
            card["example"] = {"question_type": ex.question_type, "gold_answer": ex.gold_answer}
            cards.append(card)
            print(
                f"{ex.question_type}: state={answer.state} verdict={answer.verdict} "
                f"calls={answer.cost.calls} cache_hit={answer.cost.cache_hit} "
                f"model={answer.cost.model} real_calls_so_far={counter['calls']}"
            )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "examples.json").write_text(
        json.dumps({"model": MODEL, "answers": cards}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"real provider calls this run: {counter['calls']}")
    return 0 if all(c["state"] != "error" for c in cards) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--graph", type=Path, required=True, help="SQLite graph of the hosted copy")
    ap.add_argument("--out", type=Path, default=ROOT / "cache" / "demo")
    ap.add_argument("--max-calls", type=int, default=12)
    return asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
