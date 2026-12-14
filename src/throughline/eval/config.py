"""Typed loader for ``config/eval.toml``."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = ROOT / "config" / "eval.toml"

QUESTION_TYPES = ("comparison_query", "inference_query", "temporal_query", "null_query")


@dataclass(frozen=True)
class EvalConfig:
    seed: int = 20261215
    size: int = 200
    dev_size: int = 30
    queries: str = "data/raw/MultiHopRAG.json"
    ids_file: str = "data/sample_ids.json"
    concurrency: int = 2
    results_dir: str = "data/results"
    workspace: str = "builtin_multihop"
    purpose: str = "eval"
    backend: str = "hydradb"
    embed_model: str = "BAAI/bge-small-en-v1.5"
    chunk_tokens: int = 512
    overlap_tokens: int = 64
    k: int = 7
    index_dir: str = ".cache/vector_index"
    prices: dict[str, tuple[float, float]] = field(default_factory=dict)
    root: Path = ROOT

    def path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else self.root / p


def load_eval_config(path: Path | str | None = None) -> EvalConfig:
    cfg_path = Path(path or DEFAULT_CONFIG)
    raw = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    s, r, v = raw.get("sample", {}), raw.get("run", {}), raw.get("vector", {})
    d = EvalConfig()
    prices = {
        m: (float(p["input_per_million"]), float(p["output_per_million"]))
        for m, p in raw.get("price", {}).items()
    }
    return EvalConfig(
        seed=int(s.get("seed", d.seed)),
        size=int(s.get("size", d.size)),
        dev_size=int(s.get("dev_size", d.dev_size)),
        queries=s.get("queries", d.queries),
        ids_file=s.get("ids_file", d.ids_file),
        concurrency=int(r.get("concurrency", d.concurrency)),
        results_dir=r.get("results_dir", d.results_dir),
        workspace=r.get("workspace", d.workspace),
        purpose=r.get("purpose", d.purpose),
        backend=r.get("backend", d.backend),
        embed_model=v.get("embed_model", d.embed_model),
        chunk_tokens=int(v.get("chunk_tokens", d.chunk_tokens)),
        overlap_tokens=int(v.get("overlap_tokens", d.overlap_tokens)),
        k=int(v.get("k", d.k)),
        index_dir=v.get("index_dir", d.index_dir),
        prices=prices,
        root=cfg_path.resolve().parents[1],
    )
