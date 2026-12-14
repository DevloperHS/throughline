"""Eval report (SPEC 10, D-075): a table to stdout, summary.csv, summary.md and settings.json.

Accuracy is per system, overall and per question type, with 95% Wilson intervals. Latency
percentiles (linear interpolation between ranks) use only rows that made at least one real
provider call; replayed cache hits are reported separately. Cost: mean tokens per question, spend
$0.00 (free tier), and a list-price equivalent only when ``config/eval.toml`` or
``config/answer.toml`` holds a price for the model, else ``n/a``.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from throughline.answer.config import load_answer_config
from throughline.answer.prompt import prompt_id
from throughline.eval.config import QUESTION_TYPES, EvalConfig, load_eval_config
from throughline.eval.runner import QUESTIONS_CSV, last_rows, read_rows
from throughline.eval.sample import dataset_sha256
from throughline.ingest.corpus import Query

Z95 = 1.959964
SLICES = ("overall", *QUESTION_TYPES)
SUMMARY_COLUMNS = [
    "system", "slice", "n", "correct", "accuracy", "wilson_lo", "wilson_hi", "errors",
    "abstain_rate", "abstain_precision", "tokens_in_mean", "tokens_out_mean",
    "evidence_hit_rate", "uncached_n", "wall_p50", "wall_p95", "llm_p50", "llm_p95",
    "cached_n", "cached_wall_p50",
]  # fmt: skip

HONESTY_NOTE = """\
Notes on what this does and does not show:
- MultiHop-RAG has no official train/test split. Numbers here come from a seeded, stratified
  sample (`data/sample_ids.json`, seed in the header) and, only if it was run, the full set of
  2,556 questions. The 30-question dev draw is the only data used for tuning; nothing was tuned
  on the sample after its first full run.
- Per-type results are reported as they are, including the types where the graph loses.
- "Beats vector RAG" is claimed only if the graph wins overall on the full set. A sample result
  is an estimate with the interval shown, not that claim.
- Scoring is automatic (see `eval/scoring.py`): a few gold answers are comparison words
  (Before, Larger) that the answer prompt does not ask for, which costs both systems equally.
"""


def wilson(correct: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a proportion; (0, 0) when there are no trials."""
    if n <= 0:
        return 0.0, 0.0
    p = correct / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def percentile(values: Sequence[float], q: float) -> float | None:
    """``q`` in [0, 100], linear interpolation between closest ranks; None when empty."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    rank = (q / 100) * (len(s) - 1)
    lo, hi = math.floor(rank), math.ceil(rank)
    return s[lo] + (s[hi] - s[lo]) * (rank - lo)


def is_uncached(row: Mapping[str, str]) -> bool:
    """A row whose answer cost at least one real provider call (latency counts only these)."""
    return int(row["calls"]) > 0 and not int(row["cache_hit"])


def _found_total(value: str) -> tuple[int, int] | None:
    if not value or "/" not in value:
        return None
    a, b = value.split("/", 1)
    return int(a), int(b)


def _round(x: float | None, nd: int = 3) -> float | str:
    return "" if x is None else round(x, nd)


def summarise(rows: Sequence[Mapping[str, str]], system: str, slice_name: str) -> dict[str, Any]:
    pool = [r for r in rows if r["system"] == system]
    if slice_name != "overall":
        pool = [r for r in pool if r["type"] == slice_name]
    n = len(pool)
    correct = sum(int(r["correct"]) for r in pool)
    lo, hi = wilson(correct, n)
    abstained = [r for r in pool if int(r["abstained"])]
    null_abstained = [r for r in abstained if r["type"] == "null_query"]
    unc = [r for r in pool if is_uncached(r)]
    cached = [r for r in pool if int(r["cache_hit"])]
    hits = [h for r in pool if (h := _found_total(r["evidence_hit"]))]
    total_gold = sum(t for _, t in hits)
    return {
        "system": system,
        "slice": slice_name,
        "n": n,
        "correct": correct,
        "accuracy": _round(correct / n if n else None),
        "wilson_lo": _round(lo if n else None),
        "wilson_hi": _round(hi if n else None),
        "errors": sum(r["state"] == "error" for r in pool),
        "abstain_rate": _round(len(abstained) / n if n else None),
        "abstain_precision": _round(len(null_abstained) / len(abstained) if abstained else None),
        "tokens_in_mean": _round(
            statistics.fmean(int(r["tokens_in"]) for r in pool) if n else None, 1
        ),
        "tokens_out_mean": _round(
            statistics.fmean(int(r["tokens_out"]) for r in pool) if n else None, 1
        ),
        "evidence_hit_rate": _round(sum(f for f, _ in hits) / total_gold if total_gold else None),
        "uncached_n": len(unc),
        "wall_p50": _round(percentile([float(r["seconds_wall"]) for r in unc], 50), 2),
        "wall_p95": _round(percentile([float(r["seconds_wall"]) for r in unc], 95), 2),
        "llm_p50": _round(percentile([float(r["seconds_llm"]) for r in unc], 50), 2),
        "llm_p95": _round(percentile([float(r["seconds_llm"]) for r in unc], 95), 2),
        "cached_n": len(cached),
        "cached_wall_p50": _round(percentile([float(r["seconds_wall"]) for r in cached], 50), 2),
    }


def null_recall(rows: Sequence[Mapping[str, str]], system: str) -> tuple[int, int]:
    pool = [r for r in rows if r["system"] == system and r["type"] == "null_query"]
    return sum(int(r["correct"]) for r in pool), len(pool)


def list_price(
    rows: Sequence[Mapping[str, str]], system: str, prices: Mapping[str, tuple[float, float]]
) -> float | None:
    """Mean list-price equivalent in USD per question, or None without a price for every model."""
    pool = [r for r in rows if r["system"] == system]
    if not pool:
        return None
    total = 0.0
    for r in pool:
        price = prices.get(r["model"])
        if price is None:
            if int(r["tokens_in"]) or int(r["tokens_out"]):
                return None
            continue
        total += (int(r["tokens_in"]) * price[0] + int(r["tokens_out"]) * price[1]) / 1e6
    return total / len(pool)


def settings_dict(
    cfg: EvalConfig, mode: str, n_questions: int, rows: Sequence[Mapping[str, str]]
) -> dict[str, Any]:
    answer = load_answer_config()
    from throughline.llm.config import load_config

    llm = load_config()
    models = sorted({r["model"] for r in rows if r["model"]}) or [llm.pinned_model]
    return {
        "date": date.today().isoformat(),
        "mode": mode,
        "questions": n_questions,
        "model": ", ".join(models),
        "pinned_model": llm.pinned_model,
        "prompt": prompt_id(answer.prompt_version),
        "temperature": answer.temperature,
        "max_output_tokens": answer.max_output_tokens,
        "context_budget_tokens": answer.context_budget_tokens,
        "graph_retrieval_budget_tokens": answer.retrieval_budget_tokens,
        "graph_k_seeds": answer.k,
        "graph_depth": answer.depth,
        "graph_rerank": answer.rerank,
        "vector_k": cfg.k,
        "vector_embed_model": cfg.embed_model,
        "chunk_tokens": cfg.chunk_tokens,
        "chunk_overlap_tokens": cfg.overlap_tokens,
        "seed": cfg.seed,
        "sample_size": cfg.size,
        "dev_size": cfg.dev_size,
        "dataset_sha256": dataset_sha256(cfg.root),
        "answerable_gate": False,
    }


def _pct(x: Any) -> str:
    return "n/a" if x == "" or x is None else f"{float(x) * 100:.1f}%"


def _num(x: Any, nd: int = 1) -> str:
    return "n/a" if x == "" or x is None else f"{float(x):.{nd}f}"


def render_markdown(
    settings: Mapping[str, Any],
    summaries: Sequence[Mapping[str, Any]],
    rows: Sequence[Mapping[str, str]],
    systems: Sequence[str],
    cfg: EvalConfig,
) -> str:
    s = settings
    out = [
        "# Eval summary",
        "",
        "## Settings",
        "",
        f"- Date: {s['date']}   mode: {s['mode']}   questions: {s['questions']}",
        f"- Model: {s['model']} (pinned: {s['pinned_model']}); temperature {s['temperature']}, "
        f"max output tokens {s['max_output_tokens']}; same for both systems",
        f"- Prompt: {s['prompt']}",
        f"- Evidence budget: {s['context_budget_tokens']} tokens in the prompt for both systems; "
        f"graph retrieval budget {s['graph_retrieval_budget_tokens']} tokens, seeds k="
        f"{s['graph_k_seeds']}, depth {s['graph_depth']}, rerank {s['graph_rerank']}; "
        f"vector top-k={s['vector_k']} chunks",
        f"- Chunks: {s['chunk_tokens']} tokens, {s['chunk_overlap_tokens']} overlap, embedder "
        f"{s['vector_embed_model']}",
        f"- Seed {s['seed']}; sample {s['sample_size']} (dev draw {s['dev_size']}); dataset "
        f"sha256 {s['dataset_sha256'][:16]}...",
        "",
        "## Accuracy",
        "",
        "| System | Slice | Correct / n | Accuracy | 95% Wilson | Abstain rate | Errors |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in summaries:
        if not r["n"]:
            continue
        out.append(
            f"| {r['system']} | {r['slice']} | {r['correct']} / {r['n']} | {_pct(r['accuracy'])} "
            f"| {_pct(r['wilson_lo'])} to {_pct(r['wilson_hi'])} | {_pct(r['abstain_rate'])} "
            f"| {r['errors']} |"
        )
    out += ["", "## Null slice and evidence", ""]
    out += [
        "| System | Null abstained | Abstain precision | Evidence-hit rate |",
        "| --- | --- | --- | --- |",
    ]
    for sysname in systems:
        ov = next(
            (r for r in summaries if r["system"] == sysname and r["slice"] == "overall"), None
        )
        if ov is None:
            continue
        ok, n = null_recall(rows, sysname)
        out.append(
            f"| {sysname} | {ok} / {n} | {_pct(ov['abstain_precision'])} "
            f"| {_pct(ov['evidence_hit_rate'])} |"
        )
    out += ["", "## Cost and latency", ""]
    out += [
        "| System | Tokens in / q | Tokens out / q | Spend | List-price equiv. / q "
        "| Uncached n | Wall p50 / p95 (s) | LLM p50 / p95 (s) | Replayed n | Replay p50 (s) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for sysname in systems:
        ov = next(
            (r for r in summaries if r["system"] == sysname and r["slice"] == "overall"), None
        )
        if ov is None:
            continue
        lp = list_price(rows, sysname, cfg.prices)
        out.append(
            f"| {sysname} | {_num(ov['tokens_in_mean'])} | {_num(ov['tokens_out_mean'])} | $0.00 "
            f"| {'n/a' if lp is None else f'${lp:.6f}'} | {ov['uncached_n']} "
            f"| {_num(ov['wall_p50'], 2)} / {_num(ov['wall_p95'], 2)} "
            f"| {_num(ov['llm_p50'], 2)} / {_num(ov['llm_p95'], 2)} "
            f"| {ov['cached_n']} | {_num(ov['cached_wall_p50'], 2)} |"
        )
    out += [
        "",
        "Latency uses uncached calls only (at least one real provider call); replayed cache hits "
        "are listed separately. Extraction and indexing tokens are reported by the ingest summary "
        "and the vector index build (0 LLM calls), not here.",
        "",
        claim_line(summaries, settings),
        "",
        HONESTY_NOTE,
    ]
    return "\n".join(out)


def claim_line(summaries: Sequence[Mapping[str, Any]], settings: Mapping[str, Any]) -> str:
    ov = {r["system"]: r for r in summaries if r["slice"] == "overall" and r["n"]}
    if "graph" not in ov or "vector" not in ov:
        return "Claim: not evaluated (both systems are needed)."
    g, v = ov["graph"], ov["vector"]
    if settings["mode"] != "full":
        return (
            f"Claim: none. This is the {settings['mode']} run, not the full set: graph "
            f"{_pct(g['accuracy'])} vs vector {_pct(v['accuracy'])} is an estimate only."
        )
    if float(g["accuracy"]) > float(v["accuracy"]):
        return (
            "Claim: on the full set the graph wins overall "
            f"({_pct(g['accuracy'])} vs {_pct(v['accuracy'])})."
        )
    return (
        f"Claim: none. On the full set the graph does not win overall "
        f"({_pct(g['accuracy'])} vs vector {_pct(v['accuracy'])})."
    )


def generate(
    out_dir: Path | str,
    *,
    mode: str,
    cfg: EvalConfig | None = None,
    ids: Sequence[str] | None = None,
    queries: Sequence[Query] | None = None,
    echo: bool = True,
) -> str:
    """Write summary.csv, summary.md and settings.json from questions.csv; returns the markdown."""
    cfg = cfg or load_eval_config()
    out = Path(out_dir)
    latest = last_rows(read_rows(out / QUESTIONS_CSV))
    wanted = set(ids) if ids is not None else None
    rows = [r for (qid, _), r in latest.items() if wanted is None or qid in wanted]
    systems = sorted({r["system"] for r in rows}, key=lambda s: (s != "graph", s))
    summaries = [summarise(rows, sysname, sl) for sysname in systems for sl in SLICES]
    settings = settings_dict(cfg, mode, len(wanted) if wanted is not None else len(rows), rows)
    md = render_markdown(settings, summaries, rows, systems, cfg)
    with (out / "summary.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        writer.writerows(summaries)
    (out / "summary.md").write_text(md + "\n", encoding="utf-8")
    (out / "settings.json").write_text(
        json.dumps(settings, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if echo:
        print(md)
    return md


def main(argv: list[str] | None = None) -> int:
    import argparse

    from throughline.eval.sample import load_ids

    p = argparse.ArgumentParser(prog="python -m throughline.eval.report")
    p.add_argument("--mode", choices=("sample", "dev", "full"), default="sample")
    p.add_argument("--out", help="results directory (default: config results_dir)")
    args = p.parse_args(argv)
    cfg = load_eval_config()
    ids = load_ids(args.mode, cfg)
    generate(args.out or cfg.path(cfg.results_dir), mode=args.mode, cfg=cfg, ids=ids)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
