"""Seeded stratified sample of the MultiHop-RAG questions (SPEC 10, D-047, D-070).

``build_sample`` takes the loaded queries and returns two disjoint draws, both proportional over
the question types (largest-remainder rounding, ties by type order):

- ``sample``: the benchmark sample (200 by default);
- ``dev``: a separate draw (30 by default) and the only data used for tuning.

Each type is shuffled once with ``random.Random(f"{seed}:{type}")`` over its ids in file order;
the sample takes the first n of the shuffle and the dev draw the next m, so the two never overlap
and the same seed always gives the same ids. ``write_sample_ids`` writes a byte-identical JSON
file for the same inputs (sorted keys, no timestamp).
"""

from __future__ import annotations

import json
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from throughline.eval.config import QUESTION_TYPES, EvalConfig, load_eval_config
from throughline.ingest.corpus import Query, load_queries, sha256_file


def allocate(
    counts: Mapping[str, int], total: int, order: Sequence[str] = QUESTION_TYPES
) -> dict[str, int]:
    """Proportional allocation of ``total`` over the types: floor, then largest remainders."""
    pool = sum(counts.get(t, 0) for t in order)
    if total > pool:
        raise ValueError(f"cannot draw {total} questions from {pool}")
    if pool == 0:
        return dict.fromkeys(order, 0)
    exact = {t: total * counts.get(t, 0) / pool for t in order}
    out = {t: int(exact[t]) for t in order}
    left = total - sum(out.values())
    ranked = sorted(order, key=lambda t: (-(exact[t] - out[t]), order.index(t)))
    for t in ranked[:left]:
        out[t] += 1
    return out


def build_sample(
    queries: Sequence[Query], seed: int | str, size: int, dev_size: int
) -> dict[str, dict[str, Any]]:
    """The sample and the dev draw: ``{"sample": {...}, "dev": {...}}`` with ids and counts."""
    by_type: dict[str, list[str]] = {t: [] for t in QUESTION_TYPES}
    for q in sorted(queries, key=lambda q: q.index):
        if q.question_type in by_type:
            by_type[q.question_type].append(q.id)
    sizes = {t: len(v) for t, v in by_type.items()}
    want = allocate(sizes, size)
    # the dev draw is proportional to the whole set, not to what is left, so they compare
    want_dev = allocate(sizes, dev_size) if dev_size else dict.fromkeys(QUESTION_TYPES, 0)
    for t in QUESTION_TYPES:
        if want[t] + want_dev[t] > sizes[t]:
            raise ValueError(f"not enough {t} questions for the sample and the dev draw")
    drawn: dict[str, dict[str, list[str]]] = {"sample": {}, "dev": {}}
    for t in QUESTION_TYPES:
        ids = list(by_type[t])
        random.Random(f"{seed}:{t}").shuffle(ids)
        n, m = want[t], want_dev.get(t, 0)
        drawn["sample"][t] = ids[:n]
        drawn["dev"][t] = ids[n : n + m]
    out: dict[str, dict[str, Any]] = {}
    for name, per_type in drawn.items():
        ids = sorted(i for v in per_type.values() for i in v)
        out[name] = {
            "size": len(ids),
            "counts": {t: len(per_type[t]) for t in QUESTION_TYPES},
            "ids": ids,
        }
    return out


def full_ids(queries: Sequence[Query]) -> list[str]:
    return [q.id for q in sorted(queries, key=lambda q: q.index)]


def dataset_sha256(root: Path) -> str:
    """The pinned sha256 of the queries file from ``config/workspaces.toml``."""
    import tomllib

    raw = tomllib.loads((root / "config" / "workspaces.toml").read_text(encoding="utf-8"))
    return raw["dataset"]["files"]["queries"]["sha256"]


def sample_document(queries: Sequence[Query], cfg: EvalConfig, sha256: str) -> dict[str, Any]:
    drawn = build_sample(queries, cfg.seed, cfg.size, cfg.dev_size)
    return {
        "seed": cfg.seed,
        "seed_scheme": 'random.Random(f"{seed}:{question_type}").shuffle(ids in file order); '
        "sample = first n, dev = next m",
        "dataset": "MultiHop-RAG MultiHopRAG.json",
        "dataset_sha256": sha256,
        "dataset_total": len(queries),
        "counts_in_dataset": dict(sorted(Counter(q.question_type for q in queries).items())),
        "sample": drawn["sample"],
        "dev": drawn["dev"],
    }


def render(doc: Mapping[str, Any]) -> str:
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def write_sample_ids(cfg: EvalConfig | None = None, *, check: bool = True) -> Path:
    """Write ``data/sample_ids.json`` (deterministic). Verifies the dataset hash when present."""
    cfg = cfg or load_eval_config()
    path = cfg.path(cfg.queries)
    pinned = dataset_sha256(cfg.root)
    if check and sha256_file(path) != pinned:
        raise RuntimeError(f"{path} does not match the sha256 pinned in config/workspaces.toml")
    doc = sample_document(load_queries(path), cfg, pinned)
    out = cfg.path(cfg.ids_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(doc), encoding="utf-8", newline="\n")
    return out


def load_ids(mode: str, cfg: EvalConfig, queries: Sequence[Query] | None = None) -> list[str]:
    """Question ids for a mode: ``sample`` and ``dev`` read the committed file, ``full`` is all."""
    if mode == "full":
        return full_ids(queries if queries is not None else load_queries(cfg.path(cfg.queries)))
    if mode not in ("sample", "dev"):
        raise ValueError(f"unknown mode {mode!r}; use sample, dev or full")
    doc = json.loads(cfg.path(cfg.ids_file).read_text(encoding="utf-8"))
    return list(doc[mode]["ids"])


if __name__ == "__main__":  # python -m throughline.eval.sample
    target = write_sample_ids()
    print(f"wrote {target}")
