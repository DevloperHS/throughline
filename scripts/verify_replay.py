"""Replay the committed eval answers and check that nothing needs a provider (#34, E-05).

For every recorded (question, system) pair in ``data/results/questions.csv`` that was actually run
(quota-exhausted rows are skipped), re-answer the question with the real system but with every
provider call blocked: a cache miss raises and is counted. Then compare the answer, tokens and
score with the recorded row. Exit 0 only when there were 0 provider calls and every row matches.

    python scripts/verify_replay.py --systems vector
    python scripts/verify_replay.py --systems graph --backend sqlite
    python scripts/verify_replay.py --systems graph,vector --backend hydradb

The graph system needs a graph store holding the built-in corpus (HydraDB, or a SQLite file
built by `make ingest INGEST_ARGS="--backend sqlite"`); the vector system needs
`.cache/vector_index` (`make eval-index`). Neither makes an LLM call.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from contextlib import AsyncExitStack
from pathlib import Path

from throughline.eval.config import load_eval_config
from throughline.eval.report import is_not_run
from throughline.eval.runner import (
    QUESTIONS_CSV,
    build_systems,
    last_rows,
    make_row,
    read_rows,
    require_builtin,
    select_queries,
)
from throughline.ingest.corpus import load_queries
from throughline.llm.client import build_default_client, set_default_client
from throughline.llm.types import LLMError
from throughline.workspaces import load_workspaces

COMPARE = (
    "answer", "correct", "abstained", "state", "tokens_in", "tokens_out", "model", "evidence_hit",
    "prompt_version", "calls", "cache_hit",
)  # fmt: skip


class Blocker:
    """Provider stand-in: any call is a cache miss and is counted, never sent."""

    name = "blocked"

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, *args: object, **kwargs: object):
        self.calls += 1
        raise LLMError("replay check: a provider call was needed (cache miss)")


async def amain(args: argparse.Namespace) -> int:
    cfg = load_eval_config()
    recorded = last_rows(
        read_rows(
            Path(args.recorded) if args.recorded else cfg.path(cfg.results_dir) / QUESTIONS_CSV
        )
    )
    names = [n.strip() for n in args.systems.split(",") if n.strip()]
    todo = [(k, r) for k, r in recorded.items() if k[1] in names and not is_not_run(r)]
    queries = {
        q.id: q
        for q in select_queries(
            load_queries(cfg.path(cfg.queries)), sorted({k[0] for k, _ in todo})
        )
    }
    client = build_default_client()
    blocker = Blocker()
    client.providers = {name: blocker for name in client.providers}
    set_default_client(client)
    workspace = require_builtin(load_workspaces()[cfg.workspace])
    sem = asyncio.Semaphore(args.concurrency)
    mismatches: list[str] = []
    done = 0
    started = time.perf_counter()
    async with AsyncExitStack() as stack:
        systems = await build_systems(
            names, cfg, workspace, stack, backend=args.backend or cfg.backend,
            cache_root=None, fresh=False,
        )  # fmt: skip

        async def one(key: tuple[str, str], old: dict[str, str]) -> None:
            nonlocal done
            qid, name = key
            async with sem:
                try:
                    new = make_row(
                        queries[qid], name, await systems[name].answer(queries[qid].text)
                    )
                except Exception as exc:  # recorded as a mismatch
                    mismatches.append(f"{qid} {name}: {type(exc).__name__}: {str(exc)[:120]}")
                    return
            diff = [c for c in COMPARE if str(new[c]) != old[c] and c not in ("calls", "cache_hit")]
            if int(new["calls"]) != 0 or (int(old["calls"]) and not int(new["cache_hit"])):
                diff.append("not_a_cache_hit")
            if diff:
                mismatches.append(f"{qid} {name}: differs in {','.join(diff)}")
            done += 1
            if done % 25 == 0:
                print(f"  {done}/{len(todo)} replayed", flush=True)

        await asyncio.gather(*(one(k, r) for k, r in todo))
    ok = not mismatches and blocker.calls == 0
    print(
        f"replayed {done} of {len(todo)} rows ({','.join(names)}, backend "
        f"{args.backend or cfg.backend}) in {time.perf_counter() - started:.0f}s: "
        f"provider calls {blocker.calls}, mismatches {len(mismatches)}"
    )
    for m in mismatches[:20]:
        print("  MISMATCH", m)
    print("REPLAY OK" if ok else "REPLAY FAILED")
    return 0 if ok else 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--systems", default="graph,vector")
    p.add_argument("--backend", choices=("hydradb", "sqlite"))
    p.add_argument("--recorded", help="questions.csv to compare with (default data/results)")
    p.add_argument("--concurrency", type=int, default=4)
    return asyncio.run(amain(p.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
