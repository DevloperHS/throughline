"""Add-sources pipeline for user workspaces (SPEC 6.1, issues #17 to #19).

URL or pasted text, then: normalise and dedupe, fetch, extract text and date, spaCy candidates,
one extraction call per pack of up to 3 articles (``user_extract``, local cache, the extraction
model only), write to the workspace's graph namespace, and update the ``article`` row.

Every article is independent: a failure ends in that row with a reason and a hint and never stops
the others. A known URL is skipped from our own database (no fetch, no call, no write).
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha1
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from throughline.db.repo import ArticleRow, Repo, utc_now
from throughline.graph.writer import write_article
from throughline.ingest.analyse import (
    ArticleExtraction,
    ExtractedEntity,
    ExtractedRelation,
    analyse_articles,
)
from throughline.ingest.candidates import (
    Candidate,
    CandidatesUnavailable,
    find_candidates,
)
from throughline.ingest.corpus import Article
from throughline.ingest.dates import UNKNOWN_TODAY, parse_date
from throughline.ingest.extract_text import extract_article
from throughline.ingest.fetch import FetchResult, fetch_url
from throughline.ingest.jobs import JOB_DONE, JOB_FAILED, JOB_RUNNING, JobRunner
from throughline.ingest.quota import (
    IngestConfig,
    QuotaMeter,
    UserExtractClient,
    extraction_model,
    load_ingest_config,
)
from throughline.ingest.urlnorm import content_hash, normalize_url
from throughline.workspaces import ReadOnlyWorkspaceError, Workspace, require_writable

log = logging.getLogger("throughline.ingest")

# Row statuses (docs/api.md). "ready" is the added state; "quota_wait" is queued for quota.
QUEUED, FETCHING, EXTRACTING, WRITING = "queued", "fetching", "extracting", "writing"
READY, FAILED, DUPLICATE, QUOTA_WAIT = "ready", "failed", "duplicate", "quota_wait"
IN_PROGRESS = (QUEUED, FETCHING, EXTRACTING, WRITING)
TERMINAL = (READY, FAILED, DUPLICATE, QUOTA_WAIT)

PASTE = "Paste the article text instead."
# reason -> (plain words, what to do)
REASONS: dict[str, tuple[str, str]] = {
    "unreachable": ("We could not reach that address.", "Check the link, then retry or " + PASTE),
    "timed_out": ("The site took too long to answer.", "Retry, or " + PASTE.lower()),
    "http_error": ("The site answered with an error.", "Retry later, or " + PASTE.lower()),
    "blocked_or_paywalled": (
        "The site blocked us or asks for a login or subscription.",
        PASTE,
    ),
    "not_html": ("That link is not a web page (a PDF, image or file).", PASTE),
    "too_large": ("The page is larger than 5 MB.", PASTE),
    "redirected_to_homepage": (
        "The link redirects to the site's home page, so the article may have moved.",
        "Find the current link, or " + PASTE.lower(),
    ),
    "too_short": ("There is too little text to read (the page may need JavaScript).", PASTE),
    "non_english": ("The text is not in English.", "Only English articles are supported."),
    "extraction_failed": ("We could not find the article text on that page.", PASTE),
    "llm_error": (
        "The model could not read this article just now.",
        "Retry in a few minutes.",
    ),
    "write_failed": ("We could not save this article to the graph.", "Retry."),
    "interrupted": ("The server restarted while this was running.", "Retry."),
    "duplicate_url": ("This address is already in your workspace.", ""),
    "duplicate_content": ("The same text is already in your workspace under another link.", ""),
    "quota_reached": (
        "Quota reached, resumes after the reset.",
        "It will run when the quota resets, or on the next refresh.",
    ),
}
DATE_WARNING = "Date unknown, using today. Edit the date so as-of questions work."

Fetcher = Callable[[str], FetchResult]
GraphFor = Callable[[Workspace], Awaitable[Any]]


# --- helpers ------------------------------------------------------------------------------------
def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def parse_user_date(value: Any, now: datetime | None = None) -> datetime | None:
    """A user-typed date (``YYYY-MM-DD`` or ISO) as UTC, or None when invalid or in the future."""
    dt = parse_date(value)
    now = now or datetime.now(UTC)
    if dt is None or dt.year < 1995 or dt > now + timedelta(days=1):
        return None
    return dt


def _source_kind(date_source: str | None) -> str:
    return "page" if (date_source or "").startswith("page") else (date_source or "")


def _state(row: ArticleRow) -> dict[str, Any]:
    try:
        data = json.loads(row.extraction_state or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def row_dict(row: ArticleRow) -> dict[str, Any]:
    """The public shape of an article row (docs/api.md ``sources`` items)."""
    st = _state(row)
    reason = row.fail_reason
    words, hint = REASONS.get(reason or "", ("", ""))
    pending = bool(st.get("pending_rewrite"))
    warning = DATE_WARNING if row.date_source == UNKNOWN_TODAY else None
    return {
        "article_id": row.id,
        "workspace_id": row.workspace_id,
        "source_url": row.source_url,
        "title": row.title,
        "outlet": row.outlet,
        "published_at": row.published_at,
        "date_source": row.date_source,
        "date_warning": warning,
        "date_edit_pending_rewrite": pending,
        "status": row.status,
        "fail_reason": reason,
        "fail_message": words or None,
        "retry_hint": hint or None,
        "can_retry": row.status in (FAILED, QUOTA_WAIT) or pending,
        "can_paste": row.status == FAILED,
        "note": st.get("note") or None,
        "text_source": st.get("text_source", "url"),
        "entities": st.get("entities", 0),
        "relations": st.get("relations", 0),
        "calls": round(float(row.calls or 0), 3),
        "tokens_in": int(round(float(row.tokens_in or 0))),
        "tokens_out": int(round(float(row.tokens_out or 0))),
        "seconds": round(float(row.seconds or 0), 2),
        "cost_usd": 0.0,
        "stock_calls_estimate": row.stock_calls_estimate,
        "ingested_at": row.ingested_at,
    }


def _store_state(row: ArticleRow, **changes: Any) -> str:
    st = _state(row)
    st.update(changes)
    return json.dumps(st, ensure_ascii=False)


def extraction_to_json(ex: ArticleExtraction) -> dict[str, Any]:
    return {
        "entities": [vars(e) for e in ex.entities],
        "relations": [vars(r) for r in ex.relations],
        "stock_calls_estimate": ex.stock_calls_estimate,
    }


def extraction_from_json(url: str, title: str, data: dict[str, Any]) -> ArticleExtraction:
    return ArticleExtraction(
        url=url,
        title=title,
        entities=[ExtractedEntity(**e) for e in data.get("entities", [])],
        relations=[ExtractedRelation(**r) for r in data.get("relations", [])],
        stock_calls_estimate=int(data.get("stock_calls_estimate", 0)),
    )


def redate(ex: ArticleExtraction, new_day: str) -> ArticleExtraction:
    """Move every relation that took the article's date to the new date (dates the article text
    states for itself stay)."""
    for i, rel in enumerate(ex.relations):
        if not rel.date_from_text:
            ex.relations[i] = ExtractedRelation(**{**vars(rel), "event_date": new_day})
    return ex


def _is_http(url: str) -> bool:
    try:
        parts = urlsplit(url.strip())
        return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def paste_url(title: str, text: str) -> str:
    return "pasted:" + sha1(f"{title}\n{text}".encode()).hexdigest()[:16]


@dataclass
class Entry:
    """One requested source after dedupe: the row plus whether it needs processing."""

    row: ArticleRow
    run: bool
    note: str | None = None
    already: bool = False


# --- service ------------------------------------------------------------------------------------
class SourcesService:
    def __init__(
        self,
        repo: Repo,
        client_fn: Callable[[], Any],
        graph_for: GraphFor,
        *,
        fetcher: Fetcher | None = None,
        candidates: Callable[[str], list[Candidate]] | None = None,
        config: IngestConfig | None = None,
        meter: QuotaMeter | None = None,
        html_cache: Path | str = ".cache/html",
    ) -> None:
        self.repo = repo
        self.client_fn = client_fn
        self.graph_for = graph_for
        self.config = config or load_ingest_config()
        self.fetcher: Fetcher = fetcher or (lambda url: fetch_url(url, cache_dir=html_cache))
        self._candidates = candidates or find_candidates
        self._meter = meter
        self._default_meter: QuotaMeter | None = None
        self.jobs = JobRunner(repo)
        self._extract_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._degraded_logged = False
        self.degraded_candidates = False
        self._pending_ids: dict[int, list[int]] = {}

    # --- wiring -----------------------------------------------------------------------------
    @property
    def meter(self) -> QuotaMeter:
        if self._meter is not None:  # injected (tests)
            return self._meter
        client = self.client_fn()
        own = getattr(client, "meter", None)  # a visitor, demo or replay client carries its own
        if own is not None:
            return own
        if self._default_meter is None:
            self._default_meter = QuotaMeter(
                self.repo,
                client,
                self.config.daily_extraction_cap,
                pack_size=self.config.pack_size,
            )
        return self._default_meter

    def candidates(self, text: str) -> list[Candidate]:
        try:
            return self._candidates(text)
        except CandidatesUnavailable:
            if not self._degraded_logged:
                log.warning("spaCy model missing: extracting without candidate hints")
                self._degraded_logged = True
            self.degraded_candidates = True
            return []

    def recover(self) -> int:
        """Rows left half-done by a previous process end as failed ``interrupted``."""
        n = 0
        for ws in self.repo.list_workspaces():
            if ws.kind != "user":
                continue
            for row in self.repo.list_articles(ws.id):
                if row.status in IN_PROGRESS:
                    self.repo.update_article(row.id, status=FAILED, fail_reason="interrupted")
                    n += 1
        return n

    # --- submit (synchronous part of POST: rows exist before the 202 returns) --------------
    def submit(
        self,
        ws: Workspace,
        urls: Sequence[str] = (),
        text_items: Sequence[dict[str, Any]] = (),
    ) -> tuple[int, list[Entry]]:
        require_writable(ws)  # ReadOnlyWorkspaceError, also guarded in the DB layer
        entries: list[Entry] = []
        seen: set[str] = set()
        for raw in urls:
            entry = self._add_url(ws, str(raw), seen)
            if entry:
                entries.append(entry)
        for item in text_items:
            entry = self._add_text(ws, item, seen)
            if entry:
                entries.append(entry)
        run_ids = [e.row.id for e in entries if e.run]
        kind = "add_url" if urls else "add_text"
        job_id = self.jobs.create(ws.id, kind, [e.row.id for e in entries])
        self._pending_ids[job_id] = run_ids
        return job_id, entries

    def _insert(self, ws: Workspace, url: str, **values: Any) -> ArticleRow:
        article_id = self.repo.insert_article(ws, source_url=url, **values)
        row = self.repo.get_article(article_id)
        assert row is not None
        return row

    def _add_url(self, ws: Workspace, raw: str, seen: set[str]) -> Entry | None:
        raw = raw.strip()
        if not raw:
            return None
        if not _is_http(raw):
            existing = self.repo.get_article_by_url(ws.id, raw[:500])
            if existing:
                return Entry(existing, False, "Already listed.", True)
            row = self._insert(ws, raw[:500], status=FAILED, fail_reason="unreachable")
            return Entry(row, False)
        norm = normalize_url(raw)
        if norm in seen:
            return None
        seen.add(norm)
        existing = self.repo.get_article_by_url(ws.id, norm)
        if existing is None:
            return Entry(self._insert(ws, norm, status=QUEUED, ingested_at=utc_now()), True)
        if existing.status == FAILED:  # same URL again: treat as a retry
            self._reset(existing)
            return Entry(self.repo.get_article(existing.id) or existing, True, "Retrying.")
        # Known URL: skipped from our own database, nothing is fetched, called or written.
        return Entry(existing, False, REASONS["duplicate_url"][0], True)

    def _add_text(self, ws: Workspace, item: dict[str, Any], seen: set[str]) -> Entry | None:
        title = str(item.get("title") or "").strip()
        text = str(item.get("text") or "").strip()
        url_in = str(item.get("url") or "").strip()
        url = normalize_url(url_in) if _is_http(url_in) else paste_url(title, text)
        if url in seen:
            return None
        seen.add(url)
        when = parse_user_date(item.get("published_at"))
        meta: dict[str, Any] = {
            "title": title,
            "outlet": (str(item.get("outlet") or "").strip() or None),
            "published_at": _iso(when or datetime.now(UTC)),
            "date_source": "user" if when else UNKNOWN_TODAY,
            "body": text,
            "text_hash": content_hash(text),
            "ingested_at": utc_now(),
        }
        existing = self.repo.get_article_by_url(ws.id, url)
        if existing is not None and existing.status not in (FAILED, QUOTA_WAIT, DUPLICATE):
            return Entry(existing, False, REASONS["duplicate_url"][0], True)
        if len(text) < self.config.min_paste_chars:
            values = {**meta, "body": None, "status": FAILED, "fail_reason": "too_short"}
            if existing:
                self.repo.update_article(existing.id, **values)
                return Entry(self.repo.get_article(existing.id) or existing, False)
            return Entry(self._insert(ws, url, **values), False)
        values = {
            **meta,
            "status": QUEUED,
            "fail_reason": None,
            "extraction_state": json.dumps({"text_source": "pasted"}),
        }
        if existing:
            self.repo.update_article(existing.id, **values)
            row = self.repo.get_article(existing.id) or existing
        else:
            row = self._insert(ws, url, **values)
        return Entry(row, True)

    def _reset(self, row: ArticleRow) -> None:
        self.repo.update_article(
            row.id, status=QUEUED, fail_reason=None, extraction_state=_store_state(row, note=None)
        )

    # --- run ---------------------------------------------------------------------------------
    def start(self, job_id: int, ws: Workspace, article_ids: list[int] | None = None) -> None:
        ids = article_ids if article_ids is not None else self._pending_ids.pop(job_id, [])
        self.jobs.spawn(self.run_job(job_id, ws, ids))

    async def run_job(self, job_id: int, ws: Workspace, ids: list[int]) -> None:
        self.jobs.mark(job_id, JOB_RUNNING)
        try:
            await self.process(ws, ids)
            self.jobs.mark(job_id, JOB_DONE)
        except Exception as exc:  # never lose the rows: they end failed, the job says why
            log.error("job %s failed: %s", job_id, type(exc).__name__)
            for aid in ids:
                row = self.repo.get_article(aid)
                if row and row.status in IN_PROGRESS:
                    self.repo.update_article(aid, status=FAILED, fail_reason="extraction_failed")
            self.jobs.mark(job_id, JOB_FAILED, error=type(exc).__name__)

    async def process(self, ws: Workspace, ids: list[int]) -> None:
        rows = [r for r in (self.repo.get_article(i) for i in ids) if r is not None]
        sem = asyncio.Semaphore(max(1, self.config.fetch_concurrency))

        async def stage_a(row: ArticleRow) -> None:
            async with sem:
                try:
                    await self._prepare(ws, row)
                except Exception as exc:
                    log.error("prepare failed: %s", type(exc).__name__)
                    self._fail(row.id, "extraction_failed")

        await asyncio.gather(*(stage_a(r) for r in rows))
        todo = [
            r
            for r in (self.repo.get_article(i) for i in ids)
            if r is not None and r.status == EXTRACTING
        ]
        await self._extract_and_write(ws, todo)

    def _fail(self, article_id: int, reason: str, **values: Any) -> None:
        self.repo.update_article(article_id, status=FAILED, fail_reason=reason, **values)

    async def _prepare(self, ws: Workspace, row: ArticleRow) -> None:
        """Fetch and read the page (skipped when the text is already stored)."""
        if row.body:
            self.repo.update_article(row.id, status=EXTRACTING, fail_reason=None)
        else:
            self.repo.update_article(row.id, status=FETCHING)
            res = await asyncio.to_thread(self.fetcher, row.source_url)
            if not res.ok:
                return self._fail(row.id, res.reason or "unreachable")
            ex = await asyncio.to_thread(extract_article, res.html, row.source_url)
            meta = {"title": ex.title or row.title, "outlet": ex.outlet, "author": ex.author}
            if ex.reason:
                return self._fail(row.id, ex.reason, **meta)
            when = ex.published_at or datetime.now(UTC)
            self.repo.update_article(
                row.id,
                status=EXTRACTING,
                body=ex.text,
                text_hash=content_hash(ex.text),
                published_at=_iso(when),
                date_source=_source_kind(ex.date_source),
                **meta,
            )
        fresh = self.repo.get_article(row.id)
        assert fresh is not None
        twin = next(
            (
                o
                for o in self.repo.list_articles(ws.id)
                if o.id != fresh.id
                and o.text_hash
                and o.text_hash == fresh.text_hash
                and o.status in (READY, EXTRACTING, WRITING, QUOTA_WAIT)
            ),
            None,
        )
        if twin is not None:
            self.repo.update_article(
                fresh.id,
                status=DUPLICATE,
                fail_reason="duplicate_content",
                extraction_state=_store_state(
                    fresh, note=f"Same text as: {twin.title or twin.source_url}"
                ),
            )

    async def _extract_and_write(self, ws: Workspace, rows: list[ArticleRow]) -> None:
        if not rows:
            return
        size = max(1, self.config.pack_size)
        packs = [rows[i : i + size] for i in range(0, len(rows), size)]
        for n, pack in enumerate(packs):
            blocked = self.meter.blocked_by()
            if blocked:
                for later in (r for p in packs[n:] for r in p):
                    self._queue_for_quota(later, blocked)
                return
            await self._run_pack(ws, pack)

    def _queue_for_quota(self, row: ArticleRow, why: str | None) -> None:
        note = {
            "daily_cap": "Daily extraction cap reached.",
            "provider_quota": "The model's daily request limit is reached.",
            "no_model": "No extraction model is configured.",
            "demo_quota": "The shared demo quota for today is used up.",
        }.get(why or "", "Quota reached.")
        self.repo.update_article(
            row.id,
            status=QUOTA_WAIT,
            fail_reason="quota_reached",
            extraction_state=_store_state(row, note=f"{note} Resumes after the reset."),
        )

    def _article(self, row: ArticleRow) -> Article:
        return Article(
            url=row.source_url,
            title=row.title or row.source_url,
            body=row.body or "",
            outlet=row.outlet,
            author=row.author,
            published_at=parse_date(row.published_at),
        )

    async def _run_pack(self, ws: Workspace, pack: list[ArticleRow]) -> None:
        for r in pack:
            self.repo.update_article(r.id, status=EXTRACTING)
        client = self.client_fn()
        model = extraction_model(client)
        if model is None:
            for r in pack:
                self._queue_for_quota(r, "no_model")
            return
        wrapped = UserExtractClient(client, model)
        arts = [self._article(r) for r in pack]
        started = time.perf_counter()
        try:
            async with self._extract_lock:
                exs = await asyncio.to_thread(
                    analyse_articles,
                    arts,
                    client=wrapped,
                    pack=self.config.pack_size,
                    candidates=self.candidates,
                    purpose="user_extract",
                    rules_version=self.config.rules_version,
                )
        except Exception as exc:
            log.error("extraction crashed: %s", type(exc).__name__)
            for r in pack:
                self._fail(r.id, "llm_error")
            return
        self.meter.record(round(sum(e.calls for e in exs)))
        for row, ex in zip(pack, exs, strict=True):
            costs = {
                "calls": round(ex.calls, 3),
                "tokens_in": round(ex.tokens_in),
                "tokens_out": round(ex.tokens_out),
                "seconds": round(ex.seconds or (time.perf_counter() - started) / len(pack), 2),
                "stock_calls_estimate": float(ex.stock_calls_estimate or 24),
            }
            if ex.failed:
                self.repo.update_article(row.id, **costs)
                blocked = self.meter.blocked_by()
                if blocked in ("daily_cap", "provider_quota"):
                    self._queue_for_quota(row, blocked)
                else:
                    self._fail(row.id, "llm_error")
                continue
            await self._write(ws, row, arts[pack.index(row)], ex, costs)

    async def _write(
        self, ws: Workspace, row: ArticleRow, article: Article, ex: ArticleExtraction, costs: dict
    ) -> None:
        self.repo.update_article(row.id, status=WRITING, **costs)
        try:
            graph = await self.graph_for(ws)
            async with self._write_lock:
                res = await write_article(graph, ws, article, ex)
        except ReadOnlyWorkspaceError:
            raise
        except Exception as exc:  # D-040: SelfGraph can raise TypeError on HydraDB; retry works
            log.error("graph write failed: %s", type(exc).__name__)
            self._fail(row.id, "write_failed")
            return
        fresh = self.repo.get_article(row.id) or row
        note = (
            "No relations were found; the text is stored for passages only."
            if res.extraction == "empty"
            else None
        )
        if self.degraded_candidates:
            note = (note + " " if note else "") + "Candidate hints were off (spaCy model missing)."
        self.repo.update_article(
            row.id,
            status=READY,
            fail_reason=None,
            ingested_at=utc_now(),
            extraction_state=_store_state(
                fresh,
                state=res.extraction,
                entities=len(ex.entities),
                relations=len(ex.relations),
                extraction=extraction_to_json(ex),
                pending_rewrite=False,
                note=note,
            ),
        )
        self.repo.refresh_user_range(ws.id)

    # --- retry, resume, edit ------------------------------------------------------------------
    def retry(self, article_id: int) -> tuple[ArticleRow, int | None]:
        """Re-queue a failed or quota-waiting row (text already stored is not fetched again).
        Returns the row and the job id, or None as job id when nothing needs to run."""
        row = self.repo.get_article(article_id)
        if row is None:
            raise KeyError(article_id)
        if row.status not in (FAILED, QUOTA_WAIT):
            raise ValueError("not_retryable")
        self._reset(row)
        job_id = self.jobs.create(row.workspace_id, "add_url", [row.id], retry=True)
        self._pending_ids[job_id] = [row.id]
        return self.repo.get_article(row.id) or row, job_id

    def queued_rows(self, workspace_id: str) -> list[ArticleRow]:
        return self.repo.list_articles(workspace_id, status=QUOTA_WAIT)

    def resume_queued(self, ws: Workspace) -> int | None:
        """Start a job for the rows waiting on quota, if there is quota now. The refresh in #20
        calls this first. Returns the job id, or None when nothing waits or quota is still out."""
        rows = self.queued_rows(ws.id)
        if not rows or not self.meter.can_extract():
            return None
        for r in rows:
            self._reset(r)
        ids = [r.id for r in rows]
        job_id = self.jobs.create(ws.id, "add_url", ids, resume=True)
        self.start(job_id, ws, ids)
        return job_id

    async def edit_date(self, ws: Workspace, row: ArticleRow, when: datetime) -> dict[str, Any]:
        """Set the published date (marks it ``user``). A written article is re-written so its
        facts move to the new date; when SelfGraph raises (D-040) the row keeps the new date,
        is flagged ``date_edit_pending_rewrite`` and the retry route tries the rewrite again."""
        self.repo.update_article(row.id, published_at=_iso(when), date_source="user")
        fresh = self.repo.get_article(row.id) or row
        if fresh.status == READY:
            await self._rewrite(ws, fresh)
        self.repo.refresh_user_range(ws.id)
        return row_dict(self.repo.get_article(row.id) or fresh)

    async def _rewrite(self, ws: Workspace, row: ArticleRow) -> bool:
        data = _state(row).get("extraction")
        if not row.body or data is None:
            return False
        when = parse_date(row.published_at)
        ex = redate(extraction_from_json(row.source_url, row.title, data), when.date().isoformat())
        try:
            graph = await self.graph_for(ws)
            async with self._write_lock:
                await write_article(graph, ws, self._article(row), ex)
        except Exception as exc:
            log.error("date rewrite failed: %s", type(exc).__name__)
            self.repo.update_article(
                row.id, extraction_state=_store_state(row, pending_rewrite=True)
            )
            return False
        self.repo.update_article(row.id, extraction_state=_store_state(row, pending_rewrite=False))
        return True

    async def retry_rewrite(self, ws: Workspace, row: ArticleRow) -> dict[str, Any]:
        await self._rewrite(ws, row)
        return row_dict(self.repo.get_article(row.id) or row)

    async def edit_text(self, ws: Workspace, row: ArticleRow, text: str, title: str | None):
        """Pasted text for a row: store it and run the row again (no fetch)."""
        if len(text.strip()) < self.config.min_paste_chars:
            raise ValueError("too_short")
        self.repo.update_article(
            row.id,
            body=text.strip(),
            text_hash=content_hash(text),
            title=title or row.title,
            status=QUEUED,
            fail_reason=None,
            extraction_state=_store_state(row, text_source="pasted", note=None),
        )
        job_id = self.jobs.create(ws.id, "add_text", [row.id])
        self.start(job_id, ws, [row.id])
        return job_id

    # --- views -------------------------------------------------------------------------------
    def job_view(self, job_id: int) -> dict[str, Any] | None:
        job = self.repo.get_job(job_id)
        if job is None:
            return None
        rows = [r for r in (self.repo.get_article(i) for i in self.jobs.article_ids(job)) if r]
        counts: dict[str, int] = {}
        for r in rows:
            counts[r.status] = counts.get(r.status, 0) + 1
        in_progress = sum(counts.get(s, 0) for s in IN_PROGRESS)
        return {
            "job_id": job.id,
            "workspace_id": job.workspace_id,
            "kind": job.kind,
            "state": job.state,
            "done": job.state in (JOB_DONE, JOB_FAILED),
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "error": job.error,
            "counts": counts,
            "in_progress": in_progress,
            "articles": [row_dict(r) for r in rows],
        }

    def batch_totals(self, rows: Sequence[ArticleRow]) -> dict[str, Any]:
        calls = sum(float(r.calls or 0) for r in rows)
        stock = sum(float(r.stock_calls_estimate or 0) for r in rows if r.status == READY)
        return {
            "articles": len(rows),
            "calls": round(calls, 3),
            "tokens_in": int(sum(float(r.tokens_in or 0) for r in rows)),
            "tokens_out": int(sum(float(r.tokens_out or 0) for r in rows)),
            "seconds": round(sum(float(r.seconds or 0) for r in rows), 2),
            "cost_usd": 0.0,
            "stock_calls_estimate": math.floor(stock),
        }
