"""First-start setup of a hosted copy: build the built-in graph into SQLite with no provider call.

The built-in ingest is replayed over the committed extraction cache (``cache/eval``). The client
used here has a provider that refuses every call, so a cache miss cannot reach the network: the
article is written as passages only and counted as failed (D-040 makes 2 to 4 articles fail on
the graph rewrite for the same reason on every backend).

``python -m throughline.hosting.bootstrap --data-dir /data`` builds ``graph.sqlite`` there when it
is missing and prints one JSON line with the counts. Idempotent: a finished build leaves
``graph.ready.json`` and is never repeated.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from throughline.llm.bucket import RateLimiter
from throughline.llm.cache import DiskCache
from throughline.llm.client import LLMClient
from throughline.llm.config import load_config
from throughline.llm.ledger import MemoryLedger
from throughline.llm.types import LLMError

READY_NAME = "graph.ready.json"
GRAPH_NAME = "graph.sqlite"


class _NoProvider:
    name = "none"

    def generate(self, *args: Any, **kwargs: Any):
        raise LLMError("offline build: no provider call is allowed")


def offline_client() -> LLMClient:
    config = load_config()
    return LLMClient(
        config,
        cache=DiskCache(config.root / "cache" / "eval", config.root / ".cache" / "llm"),
        limiter=RateLimiter(config),
        ledger=MemoryLedger(),
        providers={name: _NoProvider() for name in config.providers},
    )


def build_builtin_graph(data_dir: Path, *, quiet: bool = True) -> dict[str, Any]:
    """Build ``<data_dir>/graph.sqlite`` unless ``graph.ready.json`` is already there."""
    from throughline.ingest import builtin

    data_dir.mkdir(parents=True, exist_ok=True)
    ready = data_dir / READY_NAME
    graph = data_dir / GRAPH_NAME
    if ready.is_file() and graph.is_file():
        info = json.loads(ready.read_text(encoding="utf-8"))
        info["already_built"] = True
        return info
    tmp = data_dir / "graph.building.sqlite"
    for stale in data_dir.glob("graph.building.sqlite*"):
        stale.unlink()
    progress = data_dir / "ingest_progress.json"
    progress.unlink(missing_ok=True)
    summary = data_dir / "ingest_summary.json"
    previous = os.environ.get("THROUGHLINE_GRAPH_SQLITE_PATH")
    os.environ["THROUGHLINE_GRAPH_SQLITE_PATH"] = str(tmp)
    started = time.perf_counter()
    out = io.StringIO()
    sink = contextlib.redirect_stdout(out) if quiet else contextlib.nullcontext()
    argv: Sequence[str] = [
        "--backend",
        "sqlite",
        "--progress-file",
        str(progress),
        "--summary",
        str(summary),
    ]
    try:
        with sink:
            code = builtin.main(argv, client=offline_client())
    finally:  # the server that follows must open the finished file, not the temporary one
        if previous is None:
            os.environ.pop("THROUGHLINE_GRAPH_SQLITE_PATH", None)
        else:
            os.environ["THROUGHLINE_GRAPH_SQLITE_PATH"] = previous
    seconds = round(time.perf_counter() - started, 1)
    if not summary.is_file():
        raise RuntimeError(f"graph build failed (exit {code}): {out.getvalue()[-500:]}")
    s = json.loads(summary.read_text(encoding="utf-8"))
    arts = s["articles"]
    import sqlite3

    with contextlib.closing(sqlite3.connect(tmp)) as conn:  # fold the write-ahead log in
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    os.replace(tmp, graph)
    for ext in ("-wal", "-shm"):
        Path(str(tmp) + ext).unlink(missing_ok=True)
    info = {
        "articles_total": arts["total"],
        "articles_written": arts["written"] + arts["unchanged"],
        "failed_extraction": arts["failed_extraction"],
        "write_errors": arts["write_errors"],
        "relations_kept": s["relations"]["kept"],
        "provider_calls": s["this_run"]["calls_uncached"],
        "build_seconds": seconds,
        "exit_code": code,
    }
    ready.write_text(json.dumps(info), encoding="utf-8")
    info["already_built"] = False
    return info


def install_baked_graph(data_dir: Path, baked_dir: Path) -> dict[str, Any] | None:
    """Copy a graph built at image build time into ``data_dir`` when it has none of its own.

    Returns the ready info of the copied build, or None when nothing was copied (no baked graph,
    or ``data_dir`` already holds a finished one, for example on a persistent volume). The copy is
    written under a temporary name and renamed, so a stop in the middle never leaves a half file.
    """
    ready_src = baked_dir / READY_NAME
    graph_src = baked_dir / GRAPH_NAME
    if not (ready_src.is_file() and graph_src.is_file()):
        return None
    if (data_dir / READY_NAME).is_file() and (data_dir / GRAPH_NAME).is_file():
        return None
    data_dir.mkdir(parents=True, exist_ok=True)
    tmp = data_dir / "graph.copying.sqlite"
    shutil.copyfile(graph_src, tmp)
    os.replace(tmp, data_dir / GRAPH_NAME)
    shutil.copyfile(ready_src, data_dir / READY_NAME)
    info = json.loads(ready_src.read_text(encoding="utf-8"))
    info["from_baked"] = True
    return info


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m throughline.hosting.bootstrap")
    ap.add_argument(
        "--data-dir", type=Path, default=Path(os.environ.get("THROUGHLINE_DATA_DIR", "/data"))
    )
    args = ap.parse_args(argv)
    info = build_builtin_graph(args.data_dir)
    print(json.dumps(info))
    return 0 if info.get("provider_calls", 0) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
