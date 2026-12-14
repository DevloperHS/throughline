"""Eval runner (SPEC 10, D-074): ``python -m throughline.eval.runner --mode sample|dev|full``.

- Refuses any workspace except the read-only built-in one (E-01).
- Bounded concurrency (default 2); the LLM client's token bucket still enforces the RPM limit.
- Resumable: one row per (question, system) is appended to ``questions.csv`` as soon as it is
  done; a rerun skips rows already there. A row with ``state=error`` is retried on the next run
  (the report uses the last row per question and system). In the report an error row is wrong,
  except a daily-quota LLMError, which is ``not_run`` (D-130).
- A lock file next to the CSV stops two runs writing it at once.
- ``--fresh`` ignores cache entries (``make eval-fresh``); ``--cache-root`` redirects the eval
  cache so a smoke run leaves ``cache/eval/`` untouched.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
import time
from collections.abc import Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from throughline.eval.config import EvalConfig, load_eval_config
from throughline.eval.sample import load_ids
from throughline.eval.scoring import score
from throughline.eval.types import STATE_ERROR, System, SystemAnswer
from throughline.ingest.corpus import Query, load_queries
from throughline.workspaces import BUILTIN_ID, Workspace, load_workspaces

COLUMNS = [
    "id", "type", "question", "gold", "system", "answer", "correct", "abstained", "state",
    "tokens_in", "tokens_out", "seconds_llm", "seconds_wall", "calls", "cache_hit", "model",
    "evidence_hit", "prompt_version", "error",
]  # fmt: skip
QUESTIONS_CSV = "questions.csv"


class WorkspaceRefused(ValueError):
    """The benchmark runs on the built-in workspace only (E-01)."""


class RunLocked(RuntimeError):
    """Another run holds the lock on this results directory."""


def require_builtin(workspace: Workspace) -> Workspace:
    if workspace.id != BUILTIN_ID or workspace.kind != "builtin" or not workspace.read_only:
        raise WorkspaceRefused(
            f"eval runs on the built-in workspace {BUILTIN_ID!r} only, not {workspace.id!r}"
        )
    return workspace


# --- lock --------------------------------------------------------------------------------
def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFO
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class RunLock:
    """``questions.csv.lock`` holding the pid; a lock of a dead pid is taken over."""

    def __init__(self, csv_path: Path) -> None:
        self.path = csv_path.with_name(csv_path.name + ".lock")

    def __enter__(self) -> RunLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    pid = int(self.path.read_text(encoding="utf-8").strip() or 0)
                except (OSError, ValueError):
                    pid = 0
                if pid and _pid_alive(pid) and pid != os.getpid():
                    raise RunLocked(f"{self.path} is held by running process {pid}") from None
                self.path.unlink(missing_ok=True)  # stale
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(str(os.getpid()))
            return self
        raise RunLocked(f"could not take {self.path}")

    def __exit__(self, *exc: object) -> None:
        self.path.unlink(missing_ok=True)


# --- results file ------------------------------------------------------------------------
def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"{path} has unexpected columns {reader.fieldnames}")
        return list(reader)


def done_keys(rows: Sequence[Mapping[str, str]]) -> set[tuple[str, str]]:
    """(id, system) pairs that finished: every row except those with ``state=error``."""
    return {(r["id"], r["system"]) for r in rows if r["state"] != STATE_ERROR}


def last_rows(rows: Sequence[Mapping[str, str]]) -> dict[tuple[str, str], Mapping[str, str]]:
    return {(r["id"], r["system"]): r for r in rows}


def evidence_hit(query: Query, urls: Sequence[str]) -> str:
    """``found/total`` of the dataset's gold evidence URLs among the retrieved ones ('' if none)."""
    gold = {e.url for e in query.evidence}
    if not gold:
        return ""
    return f"{len(gold & set(urls))}/{len(gold)}"


def make_row(query: Query, system: str, ans: SystemAnswer) -> dict[str, Any]:
    result = score(
        query.question_type,
        query.answer,
        ans.text,
        abstained=ans.abstained,
        state=ans.state,
    )
    return {
        "id": query.id,
        "type": query.question_type,
        "question": query.text,
        "gold": query.answer,
        "system": system,
        "answer": ans.text,
        "correct": int(result.correct),
        "abstained": int(ans.abstained),
        "state": ans.state,
        "tokens_in": ans.tokens_in,
        "tokens_out": ans.tokens_out,
        "seconds_llm": f"{ans.seconds_llm:.3f}",
        "seconds_wall": f"{ans.seconds_wall:.3f}",
        "calls": ans.calls,
        "cache_hit": int(ans.cache_hit),
        "model": ans.model,
        "evidence_hit": evidence_hit(query, ans.evidence_urls),
        "prompt_version": ans.prompt_version,
        "error": ans.error,
    }


def error_answer(exc: BaseException) -> SystemAnswer:
    return SystemAnswer(state=STATE_ERROR, error=f"{type(exc).__name__}: {str(exc)[:200]}")


# --- run ---------------------------------------------------------------------------------
@dataclass
class RunStats:
    planned: int = 0
    skipped: int = 0
    done: int = 0
    errors: int = 0


async def run_eval(
    queries: Sequence[Query],
    systems: Mapping[str, System],
    out_dir: Path | str,
    *,
    concurrency: int = 2,
    workspace: Workspace | None = None,
    log: Any = print,
) -> RunStats:
    """Run every (query, system) pair not already in ``questions.csv`` and append its row."""
    if workspace is not None:
        require_builtin(workspace)
    out = Path(out_dir)
    csv_path = out / QUESTIONS_CSV
    stats = RunStats()
    with RunLock(csv_path):
        done = done_keys(read_rows(csv_path))
        todo = [(q, name) for q in queries for name in systems if (q.id, name) not in done]
        stats.planned, stats.skipped = len(todo), len(queries) * len(systems) - len(todo)
        new_file = not csv_path.exists() or csv_path.stat().st_size == 0
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        sem = asyncio.Semaphore(max(1, concurrency))
        write_lock = asyncio.Lock()
        with csv_path.open("a", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            if new_file:
                writer.writeheader()
                fh.flush()

            async def one(q: Query, name: str) -> None:
                async with sem:
                    started = time.perf_counter()
                    try:
                        ans = await systems[name].answer(q.text)
                    except Exception as exc:  # recorded and counted wrong, never dropped
                        ans = error_answer(exc)
                        ans.seconds_wall = round(time.perf_counter() - started, 3)
                row = make_row(q, name, ans)
                async with write_lock:
                    writer.writerow(row)
                    fh.flush()
                    stats.done += 1
                    stats.errors += ans.state == STATE_ERROR
                    log(
                        f"[{stats.done}/{stats.planned}] {name:6s} {q.id} {q.question_type:16s} "
                        f"correct={row['correct']} state={ans.state} calls={ans.calls} "
                        f"wall={ans.seconds_wall:.1f}s"
                        + (f" ERROR {ans.error}" if ans.error else "")
                    )

            await asyncio.gather(*(one(q, name) for q, name in todo))
    return stats


def select_queries(all_queries: Sequence[Query], ids: Sequence[str]) -> list[Query]:
    by_id = {q.id: q for q in all_queries}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise ValueError(f"{len(missing)} sample ids are not in the dataset, e.g. {missing[:3]}")
    return [by_id[i] for i in ids]


async def build_systems(
    names: Sequence[str],
    cfg: EvalConfig,
    workspace: Workspace,
    stack: AsyncExitStack,
    *,
    backend: str,
    cache_root: Path | str | None,
    fresh: bool,
) -> dict[str, System]:
    """The real systems. Imports are local: SelfGraph and fastembed are optional extras."""
    from throughline.answer import CorpusCatalog, load_answer_config
    from throughline.eval.clients import build_eval_client

    answer_cfg = load_answer_config()
    client = build_eval_client(cache_root, fresh=fresh)
    catalog = CorpusCatalog()
    systems: dict[str, System] = {}
    for name in names:
        if name == "graph":
            from throughline.eval.systems.graph import GraphSystem
            from throughline.graph import open_graph

            graph = await stack.enter_async_context(
                open_graph(workspace.namespace, backend=backend)
            )
            systems[name] = GraphSystem(
                workspace, graph, catalog, client, purpose=cfg.purpose, config=answer_cfg
            )
        elif name == "vector":
            from throughline.eval.systems.vector import FastEmbedder, VectorIndex, VectorSystem

            index_dir = cfg.path(cfg.index_dir)
            if not (index_dir / "meta.json").exists():
                raise SystemExit(
                    "no vector index: run `python -m throughline.eval.systems.vector build` first"
                )
            systems[name] = VectorSystem(
                VectorIndex.load(index_dir),
                FastEmbedder(cfg.embed_model),
                catalog,
                client,
                purpose=cfg.purpose,
                config=answer_cfg,
                k=cfg.k,
            )
        else:
            raise SystemExit(f"unknown system {name!r}; use graph, vector")
    return systems


async def _amain(args: argparse.Namespace) -> int:
    cfg = load_eval_config()
    workspaces = load_workspaces()
    wid = args.workspace or cfg.workspace
    if wid not in workspaces:
        raise SystemExit(f"unknown workspace {wid!r}")
    workspace = require_builtin(workspaces[wid])  # E-01: refuse before anything is opened
    all_queries = load_queries(cfg.path(cfg.queries))
    ids = load_ids(args.mode, cfg, all_queries)
    if args.limit:
        ids = ids[: args.limit]
    queries = select_queries(all_queries, ids)
    names = [n.strip() for n in args.systems.split(",") if n.strip()]
    out_dir = Path(args.out) if args.out else cfg.path(cfg.results_dir)
    print(f"eval {args.mode}: {len(queries)} questions x {names} -> {out_dir}", flush=True)
    async with AsyncExitStack() as stack:
        systems = await build_systems(
            names,
            cfg,
            workspace,
            stack,
            backend=args.backend or cfg.backend,
            cache_root=args.cache_root,
            fresh=args.fresh,
        )
        stats = await run_eval(
            queries,
            systems,
            out_dir,
            concurrency=args.concurrency or cfg.concurrency,
            workspace=workspace,
        )
    print(
        f"done: {stats.done} run, {stats.skipped} already done, {stats.errors} errors", flush=True
    )
    if not args.no_report:
        from throughline.eval import report

        report.generate(
            out_dir, mode=args.mode, cfg=cfg, ids=[q.id for q in queries], queries=all_queries
        )
    return 1 if stats.errors else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m throughline.eval.runner")
    p.add_argument("--mode", choices=("sample", "dev", "full"), default="sample")
    p.add_argument("--systems", default="graph,vector")
    p.add_argument("--limit", type=int, help="only the first N questions of the mode")
    p.add_argument("--concurrency", type=int)
    p.add_argument("--workspace", help="must be the built-in workspace (E-01)")
    p.add_argument("--out", help="results directory (default: config results_dir)")
    p.add_argument("--cache-root", help="eval cache directory (default: cache/eval/)")
    p.add_argument("--fresh", action="store_true", help="ignore cached replies (needs quota)")
    p.add_argument("--backend", choices=("hydradb", "sqlite"), help="graph backend")
    p.add_argument("--no-report", action="store_true")
    args = p.parse_args(argv)
    try:
        return asyncio.run(_amain(args))
    except (WorkspaceRefused, RunLocked) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
