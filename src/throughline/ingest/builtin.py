"""Built-in ingest job: the MultiHop-RAG corpus into the read-only ``builtin_multihop`` namespace.

``python -m throughline.ingest.builtin`` (``make ingest``) loads ``data/raw/corpus.json``, computes
spaCy candidates, extracts with one packed LLM call per 3 articles (purpose ``builtin_extract``,
so every reply lands in the committed cache ``cache/eval/``) and writes each article with
``write_articles(..., builtin_ingest=True)``. This is the only code that passes
``builtin_ingest=True`` (D-034).

Resumable and quota aware (D-037):

- Articles go in corpus order, in fixed packs (positions ``[0:3]``, ``[3:6]`` ...), so a pack has
  the same prompt on every run and a replay hits the cache.
- ``.cache/ingest_builtin_done.json`` (ignored by git) records every written URL with compact
  per-article statistics. A restart skips done URLs without calling anything.
- A rate limit is never fought: the client's token bucket and ``Retry-After`` handling do the
  waiting. The run stops cleanly on a 429/503 storm or when more than 5% of the articles failed.
- A failed or empty extraction is still written as passages (the writer does it).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import statistics
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from throughline.graph.store import BUILTIN_WORKSPACE, GraphConfig, open_graph
from throughline.graph.writer import write_articles
from throughline.ingest.analyse import (
    DEFAULT_PACK,
    MAX_ARTICLE_CHARS,
    PURPOSE_BUILTIN,
    ROLE,
    ArticleExtraction,
    analyse_articles,
    load_template,
    prompt_id,
    truncate_text,
)
from throughline.ingest.candidates import Candidate, CandidatesUnavailable, find_candidates
from throughline.ingest.corpus import Article, load_corpus
from throughline.ingest.rules import BUILTIN_RULES_VERSION
from throughline.llm.ledger import LedgerEntry, percentile
from throughline.workspaces import Workspace, load_workspaces

ROOT = Path(__file__).resolve().parents[3]
CORPUS_PATH = ROOT / "data" / "raw" / "corpus.json"
PROGRESS_PATH = ROOT / ".cache" / "ingest_builtin_done.json"
SUMMARY_PATH = ROOT / "data" / "results" / "ingest_builtin_summary.json"
REPLAY_PATH = ROOT / ".cache" / "ingest_builtin_replay.json"

PROGRESS_VERSION = 1
SUMMARY_VERSION = 1
DEFAULT_CONCURRENCY = 2
MAX_FAILED_RATIO = 0.05
MIN_SAMPLE = 20  # articles processed before the failure ratio can stop the run
STORM_WINDOW = 30  # the last provider attempts looked at
STORM_RATIO = 0.8  # stop when more than this share of them was a 429/503 (D-039)
MIN_HEADROOM = 40  # stop when the Flash-Lite requests left today would drop under this
COOLDOWN_WINDOW = 10
COOLDOWN_RATIO = 0.5  # above this share of throttled recent attempts, pause between packs
COOLDOWN_SECONDS = 30.0
# Dry-run estimates, from the 20-article live sample (D-031): about 270 output tokens per
# article, about 250 prompt tokens per article of candidate hints and framing, 5 s per call.
EST_OUT_TOKENS_PER_ARTICLE = 270
EST_HINT_TOKENS_PER_ARTICLE = 250
EST_SECONDS_PER_CALL = 5.0


class IngestStopped(Exception):
    """The run stopped on purpose (failure threshold, throttle storm). Not a crash."""


# --- progress file ----------------------------------------------------------------------------
@dataclass
class Totals:
    """Counters that add up across resumed runs of the same ingest."""

    calls_uncached: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    n429: int = 0
    n503: int = 0
    call_errors: int = 0
    wait_seconds: float = 0.0
    latencies: list[float] = field(default_factory=list)
    models: dict[str, int] = field(default_factory=dict)
    wall_seconds: float = 0.0
    spacy_seconds: float = 0.0
    write_seconds: float = 0.0
    runs: int = 0


class ProgressFile:
    """Finished URLs with per-article statistics. A bad or foreign file means start over."""

    def __init__(self, path: Path, namespace: str, backend: str, prompt: str) -> None:
        self.path = Path(path)
        self.namespace = namespace
        self.backend = backend
        self.prompt = prompt
        self.records: dict[str, dict[str, Any]] = {}
        self.totals = Totals()
        self.base = Totals()  # totals as loaded: this run's counters are added on top
        self.note = ""

    def load(self) -> None:
        self.records, self.totals, self.note = {}, Totals(), ""
        self.base = Totals()
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:
            self.note = f"progress file unreadable ({exc.__class__.__name__}); starting over"
            return
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("version") != PROGRESS_VERSION:
                raise ValueError("unknown format")
            if (data["namespace"], data["backend"], data["prompt"]) != (
                self.namespace,
                self.backend,
                self.prompt,
            ):
                self.note = (
                    "progress file is for another namespace, backend or prompt; starting over"
                )
                return
            records = data["records"]
            if not isinstance(records, dict) or not all(
                isinstance(k, str) and isinstance(v, dict) for k, v in records.items()
            ):
                raise ValueError("bad records")
            t = data["totals"]
            totals = Totals(
                **{k: t[k] for k in Totals.__dataclass_fields__ if k in t},
            )
        except (ValueError, KeyError, TypeError) as exc:
            self.note = f"progress file is corrupt ({exc}); starting over"
            try:
                self.path.replace(self.path.with_name(self.path.name + ".corrupt"))
            except OSError:
                pass
            return
        self.records, self.totals = records, totals
        self.base = Totals(**{**totals.__dict__})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {
            "version": PROGRESS_VERSION,
            "namespace": self.namespace,
            "backend": self.backend,
            "prompt": self.prompt,
            "totals": self.totals.__dict__,
            "records": self.records,
        }
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def done(self, url: str) -> bool:
        return url in self.records


# --- per-article statistics -------------------------------------------------------------------
def article_record(ex: ArticleExtraction | None, status: str) -> dict[str, Any]:
    """Compact, JSON-safe statistics for one written article."""
    if ex is None:
        return {
            "status": status,
            "extraction": "empty",
            "relations": 0,
            "types": {},
            "raw_relations": 0,
            "drops": {},
            "stock": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "model": None,
        }
    state = "failed" if ex.failed else ("empty" if not ex.relations else "ok")
    return {
        "status": status,
        "extraction": state,
        "relations": len(ex.relations),
        "types": dict(Counter(r.type for r in ex.relations)),
        "raw_relations": ex.raw_relations,
        "drops": {k: v for k, v in ex.drops.items() if v},
        "stock": ex.stock_calls_estimate,
        "tokens_in": round(ex.tokens_in),
        "tokens_out": round(ex.tokens_out),
        "model": ex.model,
    }


def ledger_stats(entries: Sequence[LedgerEntry]) -> dict[str, Any]:
    """Provider-call counts for a slice of the ledger (this run only)."""
    ok = [e for e in entries if e.status == "ok" and not e.cache_hit]
    return {
        "calls_uncached": len(ok),
        "calls_cached": sum(1 for e in entries if e.cache_hit),
        "tokens_in": sum(e.tokens_in for e in ok),
        "tokens_out": sum(e.tokens_out for e in ok),
        "n429": sum(1 for e in entries if e.status == "429"),
        "n503": sum(1 for e in entries if e.status == "503"),
        "call_errors": sum(1 for e in entries if e.status == "error"),
        "wait_seconds": round(sum(e.wait_seconds for e in entries if not e.cache_hit), 2),
        "latencies": [e.seconds for e in ok],
        "models": dict(Counter(e.model for e in ok)),
    }


# --- planning ---------------------------------------------------------------------------------
def make_packs(articles: Sequence[Article], pack: int) -> list[list[Article]]:
    """Fixed packs in corpus order: the same prompt for the same pack on every run."""
    if pack < 1:
        raise ValueError("pack must be at least 1")
    return [list(articles[i : i + pack]) for i in range(0, len(articles), pack)]


def _needs_work(rec: dict[str, Any] | None, retry_failed: bool) -> bool:
    if rec is None:
        return True
    return retry_failed and rec.get("extraction") == "failed"


def plan(
    articles: Sequence[Article],
    done: dict[str, dict[str, Any]],
    *,
    pack: int,
    resume: bool,
    retry_failed: bool,
) -> tuple[list[list[Article]], set[str]]:
    """(packs that still have work, URLs to write)."""
    todo = {a.url for a in articles if not resume or _needs_work(done.get(a.url), retry_failed)}
    return [p for p in make_packs(articles, pack) if any(a.url in todo for a in p)], todo


def rpd_state(client: Any) -> dict[str, Any]:
    """Requests used today and left for the first extraction model, from the rate state."""
    model = client.config.chain(ROLE)[0]
    cfg = client.config.model(model)
    used = client.limiter.used_today(model)
    return {
        "model": model,
        "rpm": cfg.rpm,
        "tpm": cfg.tpm,
        "rpd": cfg.rpd,
        "used_today": used,
        "headroom": max(0, cfg.rpd - used),
        "seconds_until_reset": round(client.limiter.seconds_until_reset(model)),
    }


def throttle_ratio(entries: Sequence[LedgerEntry], window: int) -> tuple[float, int]:
    """(share of 429/503 among the last `window` provider attempts, attempts looked at)."""
    recent = [e for e in entries if not e.cache_hit][-window:]
    if not recent:
        return 0.0, 0
    return sum(1 for e in recent if e.status in ("429", "503")) / len(recent), len(recent)


def flash_headroom(client: Any) -> int:
    """Requests left today, both Flash-Lite models of the extraction chain combined.

    The daily limit is per model, so the first model's limit is used against the sum of what the
    flash-lite models of the chain have used (the conservative reading, D-039).
    """
    chain = client.config.chain(ROLE)
    models = [m for m in chain if "flash-lite" in m] or chain[:1]
    used = sum(client.limiter.used_today(m) for m in models)
    return client.config.model(models[0]).rpd - used


def dry_run_report(
    articles: Sequence[Article],
    packs: Sequence[Sequence[Article]],
    client: Any,
    *,
    pack: int,
    concurrency: int,
    skipped: int,
) -> dict[str, Any]:
    """What a real run would do, without calling anything."""
    template_tokens = math.ceil(len(load_template()) / 4)
    texts = {a.url: truncate_text(a.body, MAX_ARTICLE_CHARS)[0] for a in articles}
    in_tokens = sum(
        template_tokens
        + sum(math.ceil(len(texts[a.url]) / 4) + EST_HINT_TOKENS_PER_ARTICLE for a in p)
        for p in packs
    )
    out_tokens = sum(len(p) for p in packs) * EST_OUT_TOKENS_PER_ARTICLE
    state = rpd_state(client)
    calls = len(packs)
    minutes = max(calls / state["rpm"], calls * EST_SECONDS_PER_CALL / max(concurrency, 1) / 60)
    return {
        "articles_total": len(articles),
        "articles_already_done": skipped,
        "pack": pack,
        "planned_calls": calls,
        "planned_calls_if_nothing_done": math.ceil(len(articles) / pack),
        "estimated_tokens_in": in_tokens,
        "estimated_tokens_out": out_tokens,
        "estimated_minutes": round(minutes, 1),
        "tpm_ok": (in_tokens / max(calls, 1)) * state["rpm"] <= state["tpm"],
        **{f"extraction_{k}": v for k, v in state.items()},
        "enough_headroom": state["headroom"] >= calls,
    }


# --- the run ----------------------------------------------------------------------------------
@dataclass
class RunReport:
    articles_total: int
    processed: int = 0
    written: int = 0
    unchanged: int = 0
    failed_extraction: int = 0
    write_errors: list[str] = field(default_factory=list)
    skipped_done: int = 0
    packs_done: int = 0
    packs_planned: int = 0
    stopped: str | None = None
    wall_seconds: float = 0.0
    ledger: dict[str, Any] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return self.stopped is None and not self.write_errors


def _fmt_dur(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m" if h else (f"{m}m{s:02d}s" if m else f"{s}s")


async def run_ingest(
    articles: Sequence[Article],
    workspace: Workspace,
    graph: Any,
    *,
    client: Any,
    progress: ProgressFile,
    candidates: Callable[[str], list[Candidate]] = find_candidates,
    pack: int = DEFAULT_PACK,
    concurrency: int = DEFAULT_CONCURRENCY,
    resume: bool = True,
    retry_failed: bool = False,
    max_failed_ratio: float = MAX_FAILED_RATIO,
    min_sample: int = MIN_SAMPLE,
    storm_window: int = STORM_WINDOW,
    storm_ratio: float = STORM_RATIO,
    min_headroom: int = MIN_HEADROOM,
    cooldown_seconds: float = COOLDOWN_SECONDS,
    out: Callable[[str], None] = print,
) -> RunReport:
    """Extract and write the articles pack by pack. Saves progress after every pack."""
    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    packs, todo = plan(
        articles, progress.records, pack=pack, resume=resume, retry_failed=retry_failed
    )
    report = RunReport(
        articles_total=len(articles),
        skipped_done=len(articles) - len(todo),
        packs_planned=len(packs),
    )
    started = time.perf_counter()
    ledger_start = len(client.ledger.entries())
    spacy = {"seconds": 0.0}
    spacy_lock = threading.Lock()

    def timed_candidates(text: str) -> list[Candidate]:
        t0 = time.perf_counter()
        try:
            return candidates(text)
        finally:
            with spacy_lock:
                spacy["seconds"] += time.perf_counter() - t0

    def extract(chunk: list[Article]) -> list[ArticleExtraction]:
        return analyse_articles(
            chunk,
            client=client,
            pack=pack,
            candidates=timed_candidates,
            purpose=PURPOSE_BUILTIN,
            rules_version=BUILTIN_RULES_VERSION,  # frozen to the benchmark graph (D-140)
        )

    stop = threading.Event()
    loop = asyncio.get_running_loop()
    sem = asyncio.Semaphore(concurrency)
    pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="extract")

    async def one(chunk: list[Article]) -> list[ArticleExtraction] | None:
        async with sem:
            if stop.is_set():
                return None
            return await loop.run_in_executor(pool, extract, chunk)

    tasks = [asyncio.create_task(one(chunk)) for chunk in packs]
    write_seconds = 0.0
    failed = 0
    try:
        for chunk, task in zip(packs, tasks, strict=True):
            exts = await task
            if exts is None:
                break
            pairs = [(a, e) for a, e in zip(chunk, exts, strict=True) if a.url in todo]
            summary = await write_articles(
                graph, workspace, pairs, builtin_ingest=True, concurrency=1
            )
            write_seconds += summary.seconds
            ext_by_url = {a.url: e for a, e in pairs}
            for res in summary.results:
                prev = progress.records.get(res.url)
                status = res.status
                if status == "unchanged" and prev and prev.get("status") != "unchanged":
                    status = prev["status"]
                progress.records[res.url] = article_record(ext_by_url[res.url], status)
                report.written += 0 if res.unchanged else 1
                report.unchanged += int(res.unchanged)
                report.failed_extraction += int(ext_by_url[res.url].failed)
                failed += int(ext_by_url[res.url].failed)
            for err in summary.errors:
                report.write_errors.append(f"{err.url}: {err.error}")
                failed += 1
            report.processed += len(pairs)
            report.packs_done += 1
            _save(progress, client, ledger_start, report, spacy["seconds"], write_seconds, started)
            stats = ledger_stats(client.ledger.entries()[ledger_start:])
            out(_progress_line(report, stats, started, len(todo)))
            entries = client.ledger.entries()[ledger_start:]
            ratio, seen = throttle_ratio(entries, storm_window)
            headroom = flash_headroom(client)
            if seen >= storm_window and ratio > storm_ratio:
                report.stopped = (
                    f"stopped: {ratio:.0%} of the last {seen} provider attempts were 429/503"
                )
            elif headroom < min_headroom:
                report.stopped = (
                    f"stopped: only {headroom} Flash-Lite requests left today (minimum "
                    f"{min_headroom})"
                )
            elif report.processed >= min(min_sample, len(todo)) and (
                failed / report.processed > max_failed_ratio
            ):
                report.stopped = (
                    f"stopped: {failed} of {report.processed} articles failed "
                    f"(more than {max_failed_ratio:.0%})"
                )
            if report.stopped:
                break
            recent, n_recent = throttle_ratio(entries, COOLDOWN_WINDOW)
            if n_recent >= COOLDOWN_WINDOW and recent > COOLDOWN_RATIO and cooldown_seconds > 0:
                out(
                    f"  provider is throttling ({recent:.0%} of recent attempts): pausing "
                    f"{cooldown_seconds:.0f}s before the next pack"
                )
                client.limiter.pause(client.config.chain(ROLE)[0], cooldown_seconds)
    finally:
        stop.set()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        pool.shutdown(wait=True, cancel_futures=True)
    report.wall_seconds = time.perf_counter() - started
    report.ledger = ledger_stats(client.ledger.entries()[ledger_start:])
    report.ledger["spacy_seconds"] = round(spacy["seconds"], 2)
    report.ledger["write_seconds"] = round(write_seconds, 2)
    return report


def _save(
    progress: ProgressFile,
    client: Any,
    ledger_start: int,
    report: RunReport,
    spacy_s: float,
    write_s: float,
    started: float,
) -> None:
    """Persist records and the totals so far (totals are this run's counters on top of the base)."""
    base = progress.base
    s = ledger_stats(client.ledger.entries()[ledger_start:])
    t = Totals(
        calls_uncached=base.calls_uncached + s["calls_uncached"],
        tokens_in=base.tokens_in + s["tokens_in"],
        tokens_out=base.tokens_out + s["tokens_out"],
        n429=base.n429 + s["n429"],
        n503=base.n503 + s["n503"],
        call_errors=base.call_errors + s["call_errors"],
        wait_seconds=round(base.wait_seconds + s["wait_seconds"], 2),
        latencies=base.latencies + s["latencies"],
        models={
            m: base.models.get(m, 0) + s["models"].get(m, 0) for m in {*base.models, *s["models"]}
        },
        wall_seconds=round(base.wall_seconds + (time.perf_counter() - started), 2),
        spacy_seconds=round(base.spacy_seconds + spacy_s, 2),
        write_seconds=round(base.write_seconds + write_s, 2),
        runs=base.runs + 1,
    )
    progress.totals = t
    progress.save()


def _progress_line(report: RunReport, stats: dict[str, Any], started: float, todo: int) -> str:
    elapsed = time.perf_counter() - started
    left = max(0, todo - report.processed)
    eta = elapsed / report.processed * left if report.processed else 0
    return (
        f"[pack {report.packs_done}/{report.packs_planned}] articles "
        f"{report.processed + report.skipped_done}/{report.articles_total} | "
        f"calls {stats['calls_uncached']} (cached {stats['calls_cached']}) | "
        f"tokens in {stats['tokens_in']:,} out {stats['tokens_out']:,} | "
        f"429s {stats['n429']} 503s {stats['n503']} | failed {report.failed_extraction}"
        f"+{len(report.write_errors)} | elapsed {_fmt_dur(elapsed)} | ETA {_fmt_dur(eta)}"
    )


# --- summary ----------------------------------------------------------------------------------
def _selfgraph_pin() -> str | None:
    try:
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"selfgraph @ git\+[^@\"]+@([0-9a-f]{40})", text)
    return m.group(1) if m else None


def build_summary(
    progress: ProgressFile,
    report: RunReport,
    *,
    namespace: str,
    backend: str,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """The committed summary. Everything except ``generated_at`` and ``this_run`` is stable."""
    recs = list(progress.records.values())
    t = progress.totals
    types: Counter[str] = Counter()
    drops: Counter[str] = Counter()
    for r in recs:
        types.update(r.get("types", {}))
        drops.update(r.get("drops", {}))
    per_article = [r["relations"] for r in recs if r.get("extraction") != "failed"]
    kept = sum(r["relations"] for r in recs)
    stock = sum(r.get("stock", 0) for r in recs)
    lat = t.latencies
    rec_models = Counter(r["model"] for r in recs if r.get("model"))
    models = dict(sorted((t.models or rec_models).items()))
    related = types.get("RELATED_TO", 0)
    return {
        "version": SUMMARY_VERSION,
        "generated_at": generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "complete": report.complete and len(recs) == report.articles_total,
        "stopped": report.stopped,
        "namespace": namespace,
        "backend": backend,
        "prompt_version": prompt_id().split(" ")[0],
        "prompt_id": prompt_id(),
        "selfgraph_pin": _selfgraph_pin(),
        "models": models,
        "articles_by_model": dict(sorted(rec_models.items())),
        "articles": {
            "total": report.articles_total,
            "recorded": len(recs),
            "written": sum(1 for r in recs if r["status"] in ("created", "updated")),
            "unchanged": sum(1 for r in recs if r["status"] == "unchanged"),
            "failed_extraction": sum(1 for r in recs if r["extraction"] == "failed"),
            "empty_extraction": sum(1 for r in recs if r["extraction"] == "empty"),
            "write_errors": len(report.write_errors),
        },
        "llm": {
            "calls_uncached": t.calls_uncached,
            "calls_by_model": models,
            "tokens_in": t.tokens_in,
            "tokens_out": t.tokens_out,
            "tokens_in_per_article_shares": sum(r.get("tokens_in", 0) for r in recs),
            "tokens_out_per_article_shares": sum(r.get("tokens_out", 0) for r in recs),
            "retries_429": t.n429,
            "retries_503": t.n503,
            "call_errors": t.call_errors,
            "wait_seconds": t.wait_seconds,
            "latency_seconds_uncached": {
                "mean": round(statistics.fmean(lat), 2) if lat else None,
                "median": round(statistics.median(lat), 2) if lat else None,
                "p95": round(percentile(lat, 95), 2) if lat else None,
            },
        },
        "stock_pipeline": {
            "calls_estimate": stock,
            "calls_avoided": max(0, stock - t.calls_uncached),
            "note": "SelfGraph stock extraction: 4 calls per 512-token chunk (tokens = chars/4)",
        },
        "time": {
            "wall_seconds": t.wall_seconds,
            "spacy_seconds": t.spacy_seconds,
            "write_seconds": t.write_seconds,
            "runs": t.runs,
        },
        "relations": {
            "kept": kept,
            "raw": sum(r.get("raw_relations", 0) for r in recs),
            "per_article_mean": round(statistics.fmean(per_article), 2) if per_article else None,
            "per_article_min": min(per_article) if per_article else None,
            "per_article_max": max(per_article) if per_article else None,
            "related_to_share": round(related / kept, 3) if kept else None,
            "drops_by_type": dict(sorted(drops.items())),
            "type_histogram": dict(sorted(types.items(), key=lambda kv: (-kv[1], kv[0]))),
        },
        "this_run": {
            "processed": report.processed,
            "skipped_done": report.skipped_done,
            "written": report.written,
            "unchanged": report.unchanged,
            "calls_uncached": report.ledger.get("calls_uncached", 0),
            "calls_cached": report.ledger.get("calls_cached", 0),
            "retries_429": report.ledger.get("n429", 0),
            "retries_503": report.ledger.get("n503", 0),
            "wall_seconds": round(report.wall_seconds, 1),
        },
    }


def save_summary(summary: dict[str, Any], path: Path, *, explicit: bool) -> Path:
    """Write the summary. A run without provider calls never overwrites one that had calls."""
    path = Path(path)
    if not explicit and path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            had_calls = old.get("llm", {}).get("calls_uncached", 0) > 0
        except (OSError, ValueError, AttributeError):
            had_calls = False
        if had_calls and summary["this_run"]["calls_uncached"] == 0:
            path = REPLAY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )
    return path


# --- CLI --------------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m throughline.ingest.builtin",
        description="Ingest the MultiHop-RAG corpus into the built-in workspace.",
    )
    ap.add_argument("--backend", choices=["hydradb", "sqlite"], default=None)
    ap.add_argument("--limit", type=int, default=None, help="only the first N articles")
    ap.add_argument("--pack", type=int, default=DEFAULT_PACK, help="articles per LLM call")
    ap.add_argument(
        "--concurrency", type=int, default=DEFAULT_CONCURRENCY, help="extraction calls in flight"
    )
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    ap.add_argument(
        "--resume", action=argparse.BooleanOptionalAction, default=True, help="skip done URLs"
    )
    ap.add_argument("--retry-failed", action="store_true", help="re-extract articles that failed")
    ap.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    ap.add_argument("--progress-file", type=Path, default=PROGRESS_PATH)
    ap.add_argument("--summary", type=Path, default=None, help="summary path (default committed)")
    return ap


def main(
    argv: Sequence[str] | None = None,
    *,
    client: Any | None = None,
    candidates: Callable[[str], list[Candidate]] | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    if not args.corpus.exists():
        print(
            f"missing {args.corpus}: run `python scripts/fetch_multihop.py` to download the "
            "MultiHop-RAG corpus"
        )
        return 2
    if args.limit is not None and args.limit < 1:
        print("--limit must be at least 1")
        return 2
    articles = load_corpus(args.corpus)
    if args.limit is not None:
        articles = articles[: args.limit]
    if not articles:
        print("the corpus has no articles")
        return 2
    if client is None:
        from throughline.llm.client import get_default_client

        client = get_default_client()
    cfg = GraphConfig.from_env()
    backend = args.backend or cfg.backend
    workspace = load_workspaces()[BUILTIN_WORKSPACE]

    progress = ProgressFile(args.progress_file, workspace.namespace, backend, prompt_id())
    progress.load()
    if progress.note:
        print(f"note: {progress.note}")
    packs, todo = plan(
        articles,
        progress.records,
        pack=args.pack,
        resume=args.resume,
        retry_failed=args.retry_failed,
    )
    skipped = len(articles) - len(todo)

    if args.dry_run:
        rep = dry_run_report(
            articles,
            packs,
            client,
            pack=args.pack,
            concurrency=args.concurrency,
            skipped=skipped,
        )
        print(json.dumps(rep, indent=2))
        print(
            f"\nplan: {rep['planned_calls']} calls for {len(todo)} articles "
            f"({skipped} already done), about {rep['estimated_tokens_in']:,} tokens in and "
            f"{rep['estimated_tokens_out']:,} out, about {rep['estimated_minutes']} min. "
            f"{rep['extraction_model']}: {rep['extraction_used_today']} of "
            f"{rep['extraction_rpd']} requests used today, headroom "
            f"{rep['extraction_headroom']} (resets in "
            f"{_fmt_dur(rep['extraction_seconds_until_reset'])})."
        )
        return 0

    if candidates is None:
        try:
            find_candidates("warm up")
        except CandidatesUnavailable as exc:
            print(f"spaCy is required: {exc}")
            return 2
        candidates = find_candidates

    state = rpd_state(client)
    if packs and state["headroom"] < len(packs):
        print(
            f"warning: {len(packs)} calls planned but only {state['headroom']} requests are left "
            f"today on {state['model']}; cache hits are free, the rest waits for the reset or "
            "stops"
        )
    print(
        f"ingest {len(todo)} of {len(articles)} articles into {workspace.namespace} on {backend}: "
        f"{len(packs)} packs, pack={args.pack}, concurrency={args.concurrency}, "
        f"prompt {prompt_id()}"
    )

    async def go() -> RunReport:
        async with open_graph(workspace.namespace, backend=backend, config=cfg) as graph:
            return await run_ingest(
                articles,
                workspace,
                graph,
                client=client,
                progress=progress,
                candidates=candidates,
                pack=args.pack,
                concurrency=args.concurrency,
                resume=args.resume,
                retry_failed=args.retry_failed,
            )

    try:
        report = asyncio.run(go())
    except KeyboardInterrupt:
        print("\ninterrupted: progress is saved, run the same command to resume")
        return 130

    summary = build_summary(progress, report, namespace=workspace.namespace, backend=backend)
    dest = save_summary(summary, args.summary or SUMMARY_PATH, explicit=args.summary is not None)
    print(json.dumps(summary, indent=2))
    try:
        shown = dest.relative_to(ROOT)
    except ValueError:
        shown = dest
    print(f"\nsummary saved to {shown}")
    if report.stopped:
        print(report.stopped)
    for line in report.write_errors[:10]:
        print(f"write error: {line}")
    return 0 if report.complete else 1


if __name__ == "__main__":
    sys.exit(main())
