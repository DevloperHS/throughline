"""``POST /api/brief`` and ``GET /api/brief/print``: assemble stored rows into a brief.

No LLM and no graph calls: everything comes from ``ask_history`` and ``watch_check``.
"""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from throughline.api.errors import ApiError
from throughline.brief import render_brief, render_print_html
from throughline.db.repo import utc_now

router = APIRouter(prefix="/api")


class BriefBody(BaseModel):
    workspace_id: str
    ask_ids: list[int] = []
    watch_ids: list[int] = []
    include_changes: bool = True
    title: str | None = None


def _workspace_info(ctx: Any, workspace_id: str) -> dict[str, Any]:
    ws = ctx.workspace(workspace_id)
    row = ctx.repo.get_workspace(workspace_id)
    if ws.kind == "builtin":
        count = ws.article_count
        lo = ws.min_published.isoformat() if ws.min_published else None
        hi = ws.max_published.isoformat() if ws.max_published else None
    else:
        count = ctx.repo.count_articles(workspace_id)
        lo, hi = row.min_published, row.max_published
    return {
        "id": ws.id,
        "name": row.name,
        "article_count": count,
        "min_published": lo,
        "max_published": hi,
    }


def _caused_by(ctx: Any, workspace_id: str, ids: list[Any]) -> list[dict[str, Any]]:
    out = []
    for i in ids or []:
        art = None
        try:
            if isinstance(i, int) or str(i).isdigit():
                art = ctx.repo.get_article(int(i))
            else:
                art = ctx.repo.get_article_by_url(workspace_id, str(i))
        except Exception:  # a source we cannot resolve is still listed by id
            art = None
        if art is not None and art.workspace_id == workspace_id:
            out.append(
                {
                    "id": i,
                    "title": art.title,
                    "url": art.source_url,
                    "published_at": art.published_at,
                }
            )
        else:
            out.append({"id": i})
    return out


def assemble(ctx: Any, body: BriefBody) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (items, workspace info). 404 for unknown rows, 422 when nothing to export."""
    info = _workspace_info(ctx, body.workspace_id)
    items: list[dict[str, Any]] = []
    for ask_id in dict.fromkeys(body.ask_ids):
        row = ctx.repo.get_ask(ask_id)
        if row is None or row.workspace_id != body.workspace_id or not ctx.ask_visible(row):
            raise ApiError(404, "ask_not_found", "Unknown ask.")
        items.append({"question": row.question, "as_of": row.as_of, "answer": row.answer})
    for watch_id in dict.fromkeys(body.watch_ids):
        w = ctx.repo.get_watch(watch_id)
        if w is None or w.workspace_id != body.workspace_id:
            raise ApiError(404, "watch_not_found", "Unknown watch.")
        checks = [
            asdict(c)
            for c in ctx.repo.list_watch_checks(watch_id)
            if c.status in ("checked", "needs_review")
        ]
        if not body.include_changes:
            checks = [{**c, "changed": False} for c in checks]
        item: dict[str, Any] = {
            "watch": {"watch_id": w.id, "question": w.question, "checks": checks}
        }
        if checks and checks[-1].get("changed"):
            item["caused_by"] = _caused_by(ctx, w.workspace_id, checks[-1].get("new_source_ids"))
        items.append(item)
    if not items:
        raise ApiError(422, "nothing_to_export", "Pick at least one answer or watched question.")
    return items, info


def _filename(workspace_id: str, generated_at: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", workspace_id).strip("-") or "workspace"
    return f"throughline-brief-{slug}-{generated_at[:10]}.md"


def _ctx(request: Request) -> Any:
    return request.app.state.ctx


@router.post("/brief")
def post_brief(body: BriefBody, request: Request, format: str = "json") -> Response:
    ctx = _ctx(request)
    items, info = assemble(ctx, body)
    generated_at = utc_now()
    md = render_brief(items, workspace=info, generated_at=generated_at, title=body.title)
    filename = _filename(body.workspace_id, generated_at)
    if format == "md":
        return Response(
            md,
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return JSONResponse(
        {
            "filename": filename,
            "markdown": md,
            "item_count": len(items),
            "generated_at": generated_at,
        }
    )


def _ints(text: str) -> list[int]:
    try:
        return [int(p) for p in text.split(",") if p.strip()]
    except ValueError:
        raise ApiError(422, "invalid_ids", "ids must be comma-separated numbers.") from None


@router.get("/brief/print")
def print_brief(
    request: Request,
    workspace_id: str,
    ask_ids: str = "",
    watch_ids: str = "",
    include_changes: bool = True,
    title: str | None = None,
) -> HTMLResponse:
    body = BriefBody(
        workspace_id=workspace_id,
        ask_ids=_ints(ask_ids),
        watch_ids=_ints(watch_ids),
        include_changes=include_changes,
        title=title,
    )
    items, info = assemble(_ctx(request), body)
    md = render_brief(items, workspace=info, generated_at=utc_now(), title=title)
    return HTMLResponse(render_print_html(md, title=title or "Evidence brief"))
