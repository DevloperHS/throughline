"""Watchlist routes (issues #21, #22): save, list, stop, history and refresh.

One router, included once from ``app.py``. The logic lives in ``throughline.watch``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel

from throughline.api.errors import ApiError
from throughline.watch import WatchError, WatchService

router = APIRouter(prefix="/api")


class WatchBody(BaseModel):
    question: str
    as_of: str | None = None


def service(request: Request) -> WatchService:
    """The app's one WatchService, built on first use (tests may set it beforehand)."""
    app = request.app
    svc = getattr(app.state, "watch_service", None)
    if svc is None:
        ctx = app.state.ctx
        resume = None
        try:
            from throughline.api.routes_sources import service as sources_service

            sources = sources_service(request)
            resume = sources.resume_queued
        except Exception:  # no provider: refresh still works without resuming sources
            resume = None
        svc = WatchService(ctx, resume=resume)
        app.state.watch_service = svc
    return svc


def _fail(exc: WatchError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _ws(request: Request, workspace_id: str) -> Any:
    return request.app.state.ctx.workspace(workspace_id)


def _shared(request: Request, ws: Any) -> bool:
    """The hosted copy's built-in workspace is shared, so it has no watchlist."""
    return bool(request.app.state.ctx.hosted and ws.kind == "builtin")


@router.post("/workspaces/{workspace_id}/watches")
async def create_watch(workspace_id: str, body: WatchBody, request: Request) -> dict[str, Any]:
    ws = _ws(request, workspace_id)
    if _shared(request, ws):
        raise ApiError(
            403,
            "watch_needs_own_workspace",
            "Watching a question needs your own workspace. Add sources there first.",
        )
    request.app.state.ctx.require_model()
    try:
        return await service(request).create(ws, body.question, body.as_of)
    except WatchError as exc:
        raise _fail(exc) from None


@router.get("/workspaces/{workspace_id}/watches")
def list_watches(workspace_id: str, request: Request) -> dict[str, Any]:
    ws = _ws(request, workspace_id)
    if _shared(request, ws):
        return {"items": []}
    return service(request).list_items(ws)


@router.delete("/workspaces/{workspace_id}/watches/{watch_id}", status_code=204)
def delete_watch(workspace_id: str, watch_id: int, request: Request) -> Response:
    ws = _ws(request, workspace_id)
    try:
        service(request).deactivate(ws, watch_id)
    except WatchError as exc:
        raise _fail(exc) from None
    return Response(status_code=204)


@router.get("/watches/{watch_id}/history")
def watch_history(watch_id: int, request: Request) -> dict[str, Any]:
    w = request.app.state.ctx.repo.get_watch(watch_id)
    if w is not None:
        request.app.state.ctx.workspace(w.workspace_id)  # 404 for another visitor's watch
    try:
        return service(request).history(watch_id)
    except WatchError as exc:
        raise _fail(exc) from None


@router.post("/workspaces/{workspace_id}/refresh")
async def refresh(workspace_id: str, request: Request, dry_run: bool = False) -> dict[str, Any]:
    ws = _ws(request, workspace_id)
    if _shared(request, ws):
        raise ApiError(403, "watch_needs_own_workspace", "Refresh needs your own workspace.")
    svc = service(request)
    if dry_run:
        return svc.estimate(ws)
    request.app.state.ctx.require_model()
    return await svc.refresh(ws)
