"""Add-sources routes (issues #17 to #19). One router, included once from ``app.py``.

POST answers 202 as soon as the rows exist; a background task fetches, extracts and writes, and
the UI polls ``GET /api/jobs/{id}`` or ``GET /api/workspaces/{id}/sources``.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from throughline.api.errors import ApiError
from throughline.ingest.pipeline import (
    FAILED,
    QUOTA_WAIT,
    SourcesService,
    parse_user_date,
    row_dict,
)
from throughline.ingest.quota import load_ingest_config
from throughline.workspaces import Workspace

log = logging.getLogger("throughline.api")
router = APIRouter(prefix="/api")


class TextItem(BaseModel):
    title: str = ""
    text: str
    url: str | None = None
    outlet: str | None = None
    published_at: str | None = None


class SourcesBody(BaseModel):
    urls: list[str] | None = None
    text_items: list[TextItem] | None = None


class PatchBody(BaseModel):
    published_at: str | None = None
    text: str | None = None
    title: str | None = None


def service(request: Request) -> SourcesService:
    """The app's one SourcesService, built on first use (tests may set it beforehand)."""
    app = request.app
    svc = getattr(app.state, "sources_service", None)
    if svc is None:
        ctx = app.state.ctx
        config = None
        cap = ctx.settings.effective_max_urls
        if cap is not None:
            config = replace(load_ingest_config(), max_urls_per_request=cap)
        svc = SourcesService(ctx.repo, ctx.client, ctx.pool.get, config=config)
        svc.recover()
        app.state.sources_service = svc
    return svc


def _writable(request: Request, workspace_id: str) -> Workspace:
    ws = request.app.state.ctx.workspace(workspace_id)
    if ws.read_only:
        raise ApiError(
            403, "workspace_read_only", "This workspace is read-only. Add sources to My workspace."
        )
    return ws


def _article_ws(request: Request, article_id: int) -> tuple[Any, Workspace]:
    ctx = request.app.state.ctx
    row = ctx.repo.get_article(article_id)
    if row is None:
        raise ApiError(404, "source_not_found", "Unknown source.")
    return row, _writable(request, row.workspace_id)


def _entry(svc: SourcesService, e: Any) -> dict[str, Any]:
    out = row_dict(svc.repo.get_article(e.row.id) or e.row)
    if e.already:
        out["already_added"] = True
    if e.note and not out.get("note"):
        out["note"] = e.note
    return out


@router.post("/workspaces/{workspace_id}/sources", status_code=202)
async def add_sources(workspace_id: str, body: SourcesBody, request: Request):
    svc = service(request)
    ws = _writable(request, workspace_id)
    request.app.state.ctx.require_model()
    urls = [u for u in (body.urls or []) if u and u.strip()]
    items = [i.model_dump() for i in (body.text_items or [])]
    if not urls and not items:
        raise ApiError(422, "no_sources", "Add at least one link or some pasted text.")
    limit = svc.config.max_urls_per_request
    if len(urls) + len(items) > limit:
        raise ApiError(422, "too_many_urls", f"Add at most {limit} sources at a time.")
    job_id, entries = svc.submit(ws, urls, items)
    svc.start(job_id, ws)
    articles = [_entry(svc, e) for e in entries]
    return JSONResponse(
        status_code=202,
        content={
            "job_id": job_id,
            "state": "queued",
            "articles": articles,
            "jobs": [
                {
                    "job_id": job_id,
                    "article_id": a["article_id"],
                    "source_url": a["source_url"],
                    "state": a["status"],
                }
                for a in articles
            ],
        },
    )


@router.get("/workspaces/{workspace_id}/sources")
def list_sources(workspace_id: str, request: Request) -> dict[str, Any]:
    ctx = request.app.state.ctx
    ws = ctx.workspace(workspace_id)
    svc = service(request)
    rows = ctx.repo.list_articles(ws.id)
    return {
        "items": [row_dict(r) for r in rows],
        "totals": svc.batch_totals(rows),
        "queued": sum(1 for r in rows if r.status == QUOTA_WAIT),
    }


@router.post("/workspaces/{workspace_id}/sources/resume", status_code=202)
async def resume_sources(workspace_id: str, request: Request):
    """Process the rows waiting on quota, if there is quota now (refresh calls the same code)."""
    svc = service(request)
    ws = _writable(request, workspace_id)
    request.app.state.ctx.require_model()
    waiting = len(svc.queued_rows(ws.id))
    job_id = svc.resume_queued(ws)
    return JSONResponse(status_code=202, content={"job_id": job_id, "queued": waiting})


@router.get("/jobs/{job_id}")
def get_job(job_id: int, request: Request) -> dict[str, Any]:
    svc = service(request)
    job = svc.repo.get_job(job_id)
    if job is not None:
        request.app.state.ctx.workspace(job.workspace_id)  # 404 for another visitor's job
    view = svc.job_view(job_id)
    if view is None:
        raise ApiError(404, "job_not_found", "Unknown job.")
    return view


@router.post("/sources/{article_id}/retry")
async def retry_source(article_id: int, request: Request):
    svc = service(request)
    row, ws = _article_ws(request, article_id)
    request.app.state.ctx.require_model()
    if row.status not in (FAILED, QUOTA_WAIT):
        if row_dict(row)["date_edit_pending_rewrite"]:
            return JSONResponse(status_code=200, content=await svc.retry_rewrite(ws, row))
        raise ApiError(409, "not_retryable", "Only a failed or waiting source can be retried.")
    new_row, job_id = svc.retry(article_id)
    svc.start(job_id, ws)
    return JSONResponse(
        status_code=202,
        content={
            "job_id": job_id,
            "article_id": article_id,
            "state": "queued",
            "article": row_dict(new_row),
        },
    )


@router.patch("/sources/{article_id}")
async def patch_source(article_id: int, body: PatchBody, request: Request) -> dict[str, Any]:
    svc = service(request)
    row, ws = _article_ws(request, article_id)
    if body.published_at is None and body.text is None:
        raise ApiError(422, "invalid_request", "Send published_at, text or both.")
    when = None
    if body.published_at is not None:
        when = parse_user_date(body.published_at)
        if when is None:
            raise ApiError(422, "invalid_date", "The date must be written YYYY-MM-DD.")
    if body.text is not None and len(body.text.strip()) < svc.config.min_paste_chars:
        raise ApiError(422, "text_too_short", "The pasted text is too short to read.")
    if body.text is not None:
        request.app.state.ctx.require_model()
    out: dict[str, Any] = row_dict(row)
    if when is not None:
        out = await svc.edit_date(ws, row, when)
    if body.text is not None:
        job_id = await svc.edit_text(
            ws, svc.repo.get_article(article_id) or row, body.text, body.title
        )
        out = {**row_dict(svc.repo.get_article(article_id) or row), "job_id": job_id}
    return out


@router.get("/quota")
def quota(request: Request) -> dict[str, Any]:
    svc = service(request)
    try:
        meter = svc.meter
        queued = 0
        for w in request.app.state.ctx.repo.list_workspaces():
            if w.kind == "user" and request.app.state.ctx.visible(w.id):
                queued += len(svc.queued_rows(w.id))
        return meter.status(queued=queued)
    except ApiError:
        raise
    except Exception as exc:
        log.error("quota unavailable: %s", type(exc).__name__)
        raise ApiError(
            503, "provider_unavailable", "The model provider is not configured."
        ) from None
