"""Answer pipeline (SPEC 6.2): answerable? -> retrieve -> one LLM call -> citation check -> path.

``ask`` never raises for a failing step: a graph, provider or parsing failure becomes
``state="error"`` with a short safe message. Programmer errors (``TypeError``, ``AttributeError``,
an unknown model or role, ...) still propagate.

What the model sees is the numbered evidence SelfGraph returned, filtered in code:

- only the configured kinds (passages and relations; entity rows are names without facts);
- a relation with no attributable source is dropped (it could not be cited honestly); when
  SelfGraph returns none (an ``as_of`` read before the article date), ``graph.provenance``
  recovers it from the retrieved passages;
- a source published after the ``as_of`` / ``known_at`` cutoff is dropped, so no later article can
  appear in the answer, path or sources.

The citation check runs on that same list. Each item is checked together with its source header
(outlet, title, date) because the card shows that header next to the citation.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from throughline.answer import abstain as abstain_mod
from throughline.answer.abstain import build_abstain
from throughline.answer.catalog import ArticleMeta, SourceCatalog
from throughline.answer.config import AnswerConfig, load_answer_config
from throughline.answer.path import PathRelation, build_path, cited_numbers
from throughline.answer.prompt import EvidenceLine, build_prompt
from throughline.answer.types import (
    STATE_ABSTAIN,
    STATE_ANSWERED,
    STATE_ERROR,
    Answer,
    CitationCheck,
    Cost,
    Source,
)
from throughline.answer.verdict import ABSTAIN, is_abstain_text, verdict_from_answer
from throughline.graph.provenance import source_for_relation
from throughline.llm.types import LLMError, Result
from throughline.workspaces import Workspace

try:  # SelfGraph is an optional extra; the pipeline only needs its error base class.
    from selfgraph import SelfGraphError
except ImportError:  # pragma: no cover
    SelfGraphError = LLMError  # type: ignore[misc,assignment]

# An unknown model or role is a ValueError from the client: a caller bug, so it propagates too.
_PROGRAMMER_ERRORS = (TypeError, AttributeError, NameError, AssertionError, ImportError, ValueError)
_ANSWER_PREFIX_RE = re.compile(r"^\s*(answer\s*:\s*)", re.IGNORECASE)


# --- helpers -----------------------------------------------------------------------------
def _is_programmer_error(exc: BaseException) -> bool:
    if isinstance(exc, SelfGraphError | LLMError):
        return False
    return isinstance(exc, _PROGRAMMER_ERRORS)


def _safe_message(exc: BaseException) -> str:
    kind = type(exc).__name__
    if isinstance(exc, LLMError | SelfGraphError):
        return f"{kind}: {str(exc)[:200]}"
    return f"{kind}: the {'database' if isinstance(exc, OSError) else 'step'} failed"


def _as_text(value: date | datetime | str | None) -> str | None:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, date | datetime) else str(value)


def parse_cutoff(value: date | datetime | str | None) -> datetime | None:
    """The instant an ``as_of`` / ``known_at`` value stands for, or ``None`` when unparseable.

    Mirrors SelfGraph: a date or text without an offset is UTC; ``2021`` and ``2021-06`` are the
    start of the year or month. Relative times such as ``7d`` return ``None`` (no filter in code).
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    text = str(value).strip()
    if re.fullmatch(r"\d{4}", text):
        text += "-01-01"
    elif re.fullmatch(r"\d{4}-\d{2}", text):
        text += "-01"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def as_of_cutoff(value: date | datetime | str | None) -> datetime | None:
    """The last instant an as-of date allows. A plain date (``2023-11-22``) means the whole day
    (SPEC 6.3: nothing published after that date), so it ends at 23:59:59.999999 UTC; a full
    timestamp is used as given (D-126)."""
    cutoff = parse_cutoff(value)
    if cutoff is None:
        return None
    day_only = (isinstance(value, date) and not isinstance(value, datetime)) or (
        isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()) is not None
    )
    return cutoff + timedelta(days=1) - timedelta(microseconds=1) if day_only else cutoff


def _after(meta: ArticleMeta | None, cutoff: datetime | None) -> bool:
    if cutoff is None or meta is None or meta.published_at is None:
        return False
    published = meta.published_at
    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    return published > cutoff


@dataclass
class _Item:
    n: int
    kind: str
    id: str
    text: str
    url: str
    urls: tuple[str, ...]
    how: str
    meta: ArticleMeta | None
    evidence: Any  # the SelfGraph ContextEvidence

    @property
    def header(self) -> str:
        meta = self.meta
        if meta is None:
            return self.url
        parts = [
            meta.outlet or "",
            meta.published_at.date().isoformat() if meta.published_at else "",
        ]
        parts = [p for p in parts if p]
        parts.append(f'"{meta.title}"')
        return ", ".join(parts)

    @property
    def check_text(self) -> str:
        meta = self.meta
        head = ""
        if meta is not None:
            when = meta.published_at.date().isoformat() if meta.published_at else ""
            head = f"{meta.outlet or ''} {meta.title} {when} "
        return head + self.text


def build_items(
    evidence: Sequence[Any],
    catalog: SourceCatalog,
    kinds: Sequence[str],
    cutoff: datetime | None,
) -> tuple[list[_Item], dict[str, int]]:
    """Keep the evidence the model may see and cite. Returns items and why others were dropped."""
    dropped = {"kind": 0, "unattributed": 0, "after_cutoff": 0}
    passages = [e for e in evidence if e.kind == "passage"]
    metas = {}
    for p in passages:
        if p.source_id:
            metas[p.source_id] = catalog.lookup(p.source_id) or ArticleMeta(
                p.source_id, p.source_id
            )
    items: list[_Item] = []
    for e in evidence:
        if e.kind not in kinds:
            dropped["kind"] += 1
            continue
        urls = [u for u in (e.source_ids or []) if u]
        if not urls and e.source_id:
            urls = [e.source_id]
        how = "source_ids"
        if not urls and e.kind != "passage":
            match = source_for_relation(e, metas, passages=passages)
            if match is not None:
                urls, how = [match.url], match.how
        if not urls:
            dropped["unattributed"] += 1
            continue
        kept = [u for u in urls if not _after(catalog.lookup(u), cutoff)]
        if not kept:
            dropped["after_cutoff"] += 1
            continue
        url = kept[0]
        items.append(
            _Item(
                n=e.n,
                kind=e.kind,
                id=e.id,
                text=e.text,
                url=url,
                urls=tuple(kept),
                how=how,
                meta=catalog.lookup(url),
                evidence=e,
            )
        )
    return items, dropped


def evidence_hash(items: Sequence[_Item]) -> str | None:
    """Stable hash of the evidence set: kind, record id and text, independent of numbering."""
    if not items:
        return None
    h = hashlib.sha256()
    for kind, rid, text in sorted((i.kind, i.id, i.text) for i in items):
        h.update(f"{kind}\x1f{rid}\x1f{text}\x1e".encode())
    return h.hexdigest()


def estimate_tokens(item: _Item) -> int:
    """About 4 characters a token, plus the number and source header."""
    return (len(item.text) + len(item.header)) // 4 + 6


def trim_to_budget(items: Sequence[_Item], budget: int) -> list[_Item]:
    """Keep items in SelfGraph's order until the prompt budget is used.

    An item that does not fit is skipped and later, smaller ones may still fit (passages come
    first and are large, relation lines are small). The first item is always kept.
    """
    shown: list[_Item] = []
    used = 0
    for item in items:
        cost = estimate_tokens(item)
        if shown and used + cost > budget:
            continue
        shown.append(item)
        used += cost
    return shown


def _check_evidence(items: Sequence[_Item]) -> list[Any]:
    return [i.evidence.model_copy(update={"text": i.check_text}) for i in items]


def _problems(report: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sentence in report.uncited:
        out.append({"kind": "uncited", "sentence": sentence})
    if report.unknown:
        out.append({"kind": "unknown", "numbers": list(report.unknown)})
    for u in report.unsupported:
        out.append(
            {
                "kind": "unsupported",
                "sentence": u.sentence,
                "cited": list(u.cited),
                "missing": list(u.missing),
            }
        )
    return out


def _clean_answer(text: str) -> str:
    text = _ANSWER_PREFIX_RE.sub("", (text or "").strip())
    return re.sub(r"[ \t]+", " ", text).strip()


def _related(
    evidence: Sequence[Any], catalog: SourceCatalog, cutoff: datetime | None, limit: int
) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for e in evidence:
        for url in ([e.source_id] if e.source_id else []) + list(e.source_ids or []):
            if url in seen:
                continue
            meta = catalog.lookup(url)
            if _after(meta, cutoff):
                continue
            seen[url] = {
                "title": meta.title if meta else url,
                "outlet": meta.outlet if meta else None,
                "url": url,
                "published_at": meta.published_at.isoformat()
                if meta and meta.published_at
                else None,
            }
        if len(seen) >= limit:
            break
    return list(seen.values())[:limit]


def _path_relations(
    shown: Sequence[_Item], usable: Sequence[_Item], result: Any, cited: set[int]
) -> list[PathRelation]:
    """Relations behind the answer: cited records, plus every usable relation record from an
    article the answer cites (even one trimmed from the prompt). Hop sources are cited numbers."""
    by_id = {r.id: r for r in result.subgraph.relations}
    names = {e.id: e.name for e in result.subgraph.entities}
    cited_urls: dict[str, set[int]] = {}
    for i in shown:
        if i.n in cited:
            for u in i.urls:
                cited_urls.setdefault(u, set()).add(i.n)
    shown_ns = {i.n for i in shown}
    out: list[PathRelation] = []
    for i in usable:
        rel = by_id.get(i.id) if i.kind == "relation" else None
        if rel is None:
            continue
        backing = set(cited_urls.get(i.url, set()))
        if i.n in cited and i.n in shown_ns:
            backing.add(i.n)
        if not backing:
            continue
        out.append(
            PathRelation(
                id=rel.id,
                type=rel.type,
                from_id=rel.from_entity,
                to_id=rel.to_entity,
                from_name=names.get(rel.from_entity, rel.from_entity),
                to_name=names.get(rel.to_entity, rel.to_entity),
                event_time=rel.event_time,
                sources=tuple(sorted(backing)),
            )
        )
    return out


class _Tally:
    def __init__(self) -> None:
        self.cost = Cost()
        self._hits: list[bool] = []

    def add(self, r: Result) -> None:
        c = self.cost
        c.calls += r.calls
        c.tokens_in += r.tokens_in
        c.tokens_out += r.tokens_out
        if not r.cache_hit:
            c.llm_seconds = round(c.llm_seconds + r.seconds, 3)
        self._hits.append(r.cache_hit)
        c.cache_hit = all(self._hits)
        c.model = r.model


# --- the pipeline ------------------------------------------------------------------------
async def ask(
    workspace: Workspace,
    question: str,
    *,
    graph: Any,
    catalog: SourceCatalog,
    client: Any = None,
    as_of: date | datetime | str | None = None,
    known_at: date | datetime | str | None = None,
    purpose: str = "ask",
    config: AnswerConfig | None = None,
    context_budget_tokens: int | None = None,
    retrieval_budget_tokens: int | None = None,
    k: int | None = None,
    answerable_gate: bool | None = None,
    model: str | None = None,
    cache_scope: str | None = None,
) -> Answer:
    """Answer ``question`` from the workspace graph (SPEC 6.2). Never raises for a failed step."""
    cfg = config or load_answer_config()
    budget = (
        context_budget_tokens if context_budget_tokens is not None else cfg.context_budget_tokens
    )
    fetch_budget = (
        retrieval_budget_tokens
        if retrieval_budget_tokens is not None
        else cfg.retrieval_budget_tokens
    )
    seeds_k = k if k is not None else cfg.k
    started = time.perf_counter()
    result = Answer(
        question=question,
        workspace_id=workspace.id,
        as_of=_as_text(as_of),
        known_at=_as_text(known_at),
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        state=STATE_ERROR,
    )
    tally = _Tally()
    result.cost = tally.cost
    result.cost.prompt_version = cfg.prompt_version

    def finish() -> Answer:
        result.cost.seconds = round(time.perf_counter() - started, 3)
        result.cost.list_price_usd = (
            cfg.list_price(result.cost.model, result.cost.tokens_in, result.cost.tokens_out)
            if result.cost.model
            else None
        )
        return result

    if not (question or "").strip():
        result.error = "The question is empty."
        return finish()

    gate = cfg.answerable_gate if answerable_gate is None else answerable_gate
    cutoff = as_of_cutoff(as_of) if as_of is not None else parse_cutoff(known_at)
    try:
        await _run(
            result, tally, workspace, question, graph, catalog, client, as_of, known_at, purpose,
            cfg, budget, fetch_budget, seeds_k, model, cache_scope, cutoff, gate,
        )  # fmt: skip
    except Exception as exc:
        if _is_programmer_error(exc):
            raise
        result.state = STATE_ERROR
        result.error = _safe_message(exc)
        result.answer = None
        result.verdict = ABSTAIN.to_dict()
    return finish()


def _abstain(result: Answer, reason: str, **kw: Any) -> None:
    result.state = STATE_ABSTAIN
    result.answer = None
    result.verdict = ABSTAIN.to_dict()
    result.citation_check = CitationCheck(True, [], result.citation_check.retried, checked=False)
    result.sources = []
    result.abstain = build_abstain(reason, **kw)


async def _run(
    result: Answer,
    tally: _Tally,
    workspace: Workspace,
    question: str,
    graph: Any,
    catalog: SourceCatalog,
    client: Any,
    as_of: Any,
    known_at: Any,
    purpose: str,
    cfg: AnswerConfig,
    budget: int,
    fetch_budget: int,
    seeds_k: int,
    model: str | None,
    cache_scope: str | None,
    cutoff: datetime | None,
    gate: bool,
) -> None:
    # 1 and 2. answerable? and retrieve numbered evidence. Both are reads; they run together
    # because check_answerable is slow on HydraDB (about 37 s, measured) and retrieve about 5 s.
    # The policy is unchanged: not_answerable abstains before any LLM call.
    options: dict[str, Any] = {
        "numbered": True,
        "k": seeds_k,
        "depth": cfg.depth,
        "budget_tokens": fetch_budget,
        "as_of": as_of,
        "known_at": known_at,
    }
    if cfg.rerank:
        options["rerank"] = cfg.rerank
    if gate:
        report, retrieved = await asyncio.gather(
            graph.check_answerable(question, as_of=as_of, known_at=known_at),
            graph.retrieve(question, **options),
        )
        result.answerable_verdict = report.verdict
        missing = list(getattr(report, "missing", []) or [])
    else:
        report, missing = None, []
        retrieved = await graph.retrieve(question, **options)
    evidence = list(retrieved.evidence or [])
    usable, dropped = build_items(evidence, catalog, cfg.kinds, cutoff)
    items = trim_to_budget(usable, budget)
    result.context = {
        "retrieved": len(evidence),
        "usable": len(usable),
        "shown": len(items),
        "est_tokens": sum(estimate_tokens(i) for i in items),
    }
    result.evidence_hash = evidence_hash(items)
    result.evidence_urls = sorted({u for i in items for u in i.urls})
    related = _related(evidence, catalog, cutoff, cfg.related_titles)
    ev_texts = [str(getattr(e, "text", "") or "") for e in evidence]

    if report is not None and report.verdict == "not_answerable":
        _abstain(
            result,
            abstain_mod.REASON_NOT_ANSWERABLE,
            missing=missing,
            related=related,
            question=question,
            evidence_texts=ev_texts,
        )
        return
    if not items:
        note = None
        if dropped["after_cutoff"] and cutoff is not None:
            note = "every retrieved source is dated after the as-of date"
        elif retrieved.reason:
            note = f"retrieval returned nothing ({retrieved.reason})"
        _abstain(
            result,
            abstain_mod.REASON_NO_EVIDENCE,
            missing=missing,
            related=related,
            question=question,
            evidence_texts=ev_texts,
            note=note,
        )
        return

    # 3. one answer call
    lines = [
        EvidenceLine(i.n, i.header, i.text) for i in items
    ]  # numbers are SelfGraph's, gaps allowed
    if client is None:
        from throughline.llm.client import get_default_client

        client = get_default_client()

    async def call(previous: str | None, problems: Sequence[dict[str, Any]]) -> str:
        prompt = build_prompt(
            cfg.prompt_version, question, lines, previous=previous, problems=problems
        )
        res = await asyncio.to_thread(
            client.complete,
            prompt,
            purpose=purpose,
            model=model,
            max_tokens=cfg.max_output_tokens,
            temperature=cfg.temperature,
            role=cfg.role,
            cache_scope=cache_scope,
        )
        tally.add(res)
        return _clean_answer(res.text)

    text = await call(None, [])
    if is_abstain_text(text):
        _abstain(
            result,
            abstain_mod.REASON_INSUFFICIENT,
            missing=missing,
            related=related,
            question=question,
            evidence_texts=ev_texts,
        )
        return

    # 4. citation check, one retry
    check_items = _check_evidence(items)
    rep = await graph.check_citations(text, check_items)
    problems = _problems(rep)
    retried = False
    if problems:
        retried = True
        text = await call(text, problems)
        if is_abstain_text(text):
            result.citation_check = CitationCheck(True, [], True, checked=False)
            _abstain(
                result,
                abstain_mod.REASON_INSUFFICIENT,
                missing=missing,
                related=related,
                question=question,
                evidence_texts=ev_texts,
            )
            return
        rep = await graph.check_citations(text, check_items)
        problems = _problems(rep)
    result.citation_check = CitationCheck(not problems, problems, retried)
    result.state = STATE_ANSWERED
    result.answer = text
    result.verdict = verdict_from_answer(text).to_dict()

    # 5. sources, path
    cited = set(cited_numbers(text))
    by_n = {i.n: i for i in items}
    result.sources = [
        Source(
            n=n,
            title=(by_n[n].meta.title if by_n[n].meta else by_n[n].url),
            outlet=by_n[n].meta.outlet if by_n[n].meta else None,
            url=by_n[n].url,
            published_at=(
                by_n[n].meta.published_at.isoformat()
                if by_n[n].meta and by_n[n].meta.published_at
                else None
            ),
            passage=by_n[n].text,
            kind=by_n[n].kind,
            how=by_n[n].how,
        )
        for n in sorted(cited)
        if n in by_n
    ]
    try:
        path = build_path(
            _path_relations(items, usable, retrieved, cited),
            question=question,
            answer=text,
            max_nodes=cfg.path_max_nodes,
        )
    except Exception as exc:  # a path is decoration: never fail the answer for it
        if _is_programmer_error(exc):
            raise
        path = None
        result.path_reason = f"path failed: {type(exc).__name__}"
    if path is not None:
        result.path = path.hops
        result.path_truncated = path.truncated
        result.path_all = path.all_hops
        result.path_reason = path.reason
