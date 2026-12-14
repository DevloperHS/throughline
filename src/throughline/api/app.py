"""FastAPI app factory (SPEC 8). ``create_app(settings)`` builds an app; ``app`` is built lazily
so importing this module touches no database."""

from __future__ import annotations

import asyncio
import logging
import re
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from throughline import __version__
from throughline.answer import ask as run_ask
from throughline.answer import load_answer_config
from throughline.answer.catalog import CorpusCatalog, SourceCatalog
from throughline.api.catalog import DbCatalog
from throughline.api.errors import (
    GENERIC_MESSAGE,
    ApiError,
    error_response,
    install_error_handlers,
)
from throughline.api.graphs import GraphPool
from throughline.api.routes_benchmark import router as benchmark_router
from throughline.api.routes_brief import router as brief_router
from throughline.api.routes_sources import router as sources_router
from throughline.api.routes_watch import router as watch_router
from throughline.api.settings import GRAPH_PROBE_SECONDS, Settings
from throughline.db.repo import AskRow, Repo
from throughline.llm.ledger import summarize
from throughline.watch.asof import changed_since
from throughline.workspaces import Workspace, load_workspaces

log = logging.getLogger("throughline.api")

ROOT = Path(__file__).resolve().parents[3]
WEB_DIR = ROOT / "web"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_QUESTION_CHARS = 500  # same limit as the UI box (D-151)


class AskBody(BaseModel):
    question: str
    as_of: str | None = None
    compare_now: bool = False


class AppState:
    """Everything the routes share. Lives on ``app.state.ctx``."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.repo = Repo(settings.db_path)
        self.registry: dict[str, Workspace] = load_workspaces()
        self.pool = GraphPool(settings)
        self.asks = asyncio.Semaphore(max(1, settings.max_concurrent_asks))
        self.started_at = datetime.now(UTC).isoformat(timespec="seconds")
        self._catalogs: dict[str, SourceCatalog] = {}

    def workspace(self, workspace_id: str) -> Workspace:
        ws = self.registry.get(workspace_id)
        if ws is None or self.repo.get_workspace(workspace_id) is None:
            raise ApiError(404, "workspace_not_found", "Unknown workspace.")
        return ws

    def catalog(self, ws: Workspace) -> SourceCatalog:
        if self.settings.catalog_factory is not None:
            return self.settings.catalog_factory(ws)
        if ws.id not in self._catalogs:
            self._catalogs[ws.id] = (
                CorpusCatalog() if ws.kind == "builtin" else DbCatalog(self.repo, ws.id)
            )
        return self._catalogs[ws.id]

    def client(self) -> Any:
        """The injected client, else the process default (built lazily; may be absent in CI)."""
        if self.settings.client is not None:
            return self.settings.client
        from throughline.llm.client import get_default_client

        return get_default_client()


def _ctx(request: Request) -> AppState:
    return request.app.state.ctx


def _provider_summary(client: Any) -> dict[str, Any]:
    if client is None:
        return {"available": False}
    out: dict[str, Any] = {"available": True}
    try:
        out["ledger"] = summarize(client.ledger.entries())
        quota = []
        for name, model in client.config.models.items():
            quota.append(
                {
                    "model": name,
                    "used_today": client.limiter.used_today(name),
                    "cap": model.rpd,
                    "reset_in_seconds": round(client.limiter.seconds_until_reset(name)),
                }
            )
        out["quota"] = quota
    except Exception as exc:  # a summary must never take health down
        log.warning("provider summary failed: %s", type(exc).__name__)
        out["available"] = False
    return out


def _date_text(value: str | None) -> str | None:
    return value[:10] if value else None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    ctx = AppState(settings)
    ctx.repo.init()
    ctx.repo.seed_workspaces(ctx.registry)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await ctx.pool.close()

    app = FastAPI(title="Throughline", version=__version__, lifespan=lifespan)
    app.state.ctx = ctx
    install_error_handlers(app)
    router = APIRouter(prefix="/api")

    @router.get("/health")
    async def health(request: Request) -> dict[str, Any]:
        c = _ctx(request)
        degraded, reason = False, None
        builtin = next((w for w in c.registry.values() if w.kind == "builtin"), None)
        if builtin is not None:
            try:
                await asyncio.wait_for(c.pool.get(builtin), timeout=GRAPH_PROBE_SECONDS)
            except Exception as exc:
                degraded, reason = True, type(exc).__name__
        try:
            provider = _provider_summary(c.client())
        except Exception as exc:
            log.warning("no llm client: %s", type(exc).__name__)
            provider = {"available": False}
        return {
            "status": "degraded" if degraded else "ok",
            "version": __version__,
            "degraded": degraded,
            "degraded_reason": reason,
            "graph": {"backend": c.settings.graph_backend, "open": c.pool.open_ids},
            "eval_enabled": c.settings.eval_enabled,
            "max_concurrent_asks": c.settings.max_concurrent_asks,
            "started_at": c.started_at,
            "provider": provider,
        }

    @router.get("/workspaces")
    def list_workspaces(request: Request) -> list[dict[str, Any]]:
        c = _ctx(request)
        out = []
        for row in c.repo.list_workspaces():
            reg = c.registry.get(row.id)
            if reg is None:
                continue
            if row.kind == "builtin":
                count = reg.article_count
                lo = reg.min_published.isoformat() if reg.min_published else None
                hi = reg.max_published.isoformat() if reg.max_published else None
            else:
                count = c.repo.count_articles(row.id)
                lo, hi = _date_text(row.min_published), _date_text(row.max_published)
            out.append(
                {
                    "id": row.id,
                    "name": row.name,
                    "kind": row.kind,
                    "read_only": row.read_only,
                    "article_count": count,
                    "min_published": lo,
                    "max_published": hi,
                    "verified": reg.verified if row.kind == "builtin" else True,
                    "examples": [
                        {"question": e.question, "question_type": e.question_type}
                        for e in reg.examples
                    ],
                }
            )
        return out

    @router.post("/workspaces/{workspace_id}/ask")
    async def ask(workspace_id: str, body: AskBody, request: Request):
        c = _ctx(request)
        ws = c.workspace(workspace_id)
        question = body.question.strip()
        if not question:
            raise ApiError(422, "empty_question", "Type a question first.")
        if len(question) > MAX_QUESTION_CHARS:
            raise ApiError(
                422,
                "question_too_long",
                f"Questions can be up to {MAX_QUESTION_CHARS} characters.",
            )
        as_of: date | None = None
        if body.as_of is not None and body.as_of != "":
            try:
                if not _DATE_RE.match(body.as_of):
                    raise ValueError
                as_of = date.fromisoformat(body.as_of)
            except ValueError:
                raise ApiError(
                    422, "invalid_as_of", "as_of must be a date written YYYY-MM-DD."
                ) from None
        try:
            async with c.asks:
                graph = await c.pool.get(ws)
                answer = await run_ask(
                    ws,
                    question,
                    graph=graph,
                    catalog=c.catalog(ws),
                    client=c.client(),
                    as_of=as_of,
                    config=c.settings.answer_config,
                    answerable_gate=c.settings.answerable_gate,
                )
        except Exception as exc:
            log.error("ask failed: %s", type(exc).__name__)
            return _ask_failed(question)
        if answer.state == "error":
            log.warning("ask ended in error state: %s", (answer.error or "").split(":")[0])
            return _ask_failed(question)
        payload = answer.to_dict()
        payload["changed_since_as_of"] = None  # unknown unless compare_now was asked (D-125)
        payload["newer_sources"] = []
        if body.compare_now and as_of is not None:
            try:
                graph = await c.pool.get(ws)
                changed, newer = await changed_since(
                    graph,
                    c.catalog(ws),
                    question,
                    answer,
                    c.settings.answer_config or load_answer_config(),
                )
                payload["changed_since_as_of"], payload["newer_sources"] = changed, newer
            except Exception as exc:  # the answer stands; the note is simply absent
                log.warning("compare_now failed: %s", type(exc).__name__)
        ask_id = c.repo.insert_ask(ws.id, question, payload["as_of"], payload)
        return {**payload, "ask_id": ask_id}

    @router.get("/workspaces/{workspace_id}/history")
    def history(
        workspace_id: str, request: Request, limit: int = 50, session: bool = False
    ) -> dict[str, Any]:
        c = _ctx(request)
        ws = c.workspace(workspace_id)
        rows = c.repo.list_asks(
            ws.id, limit=max(1, min(limit, 200)), since=c.started_at if session else None
        )
        return {"workspace_id": ws.id, "items": [_history_item(r) for r in rows]}

    @router.get("/asks/{ask_id}")
    def get_ask(ask_id: int, request: Request) -> dict[str, Any]:
        row = _ctx(request).repo.get_ask(ask_id)
        if row is None:
            raise ApiError(404, "ask_not_found", "Unknown ask.")
        return _history_item(row)

    app.include_router(router)
    app.include_router(brief_router)
    app.include_router(benchmark_router)  # issue #29
    app.include_router(sources_router)  # issues #17 to #19
    app.include_router(watch_router)  # issues #21, #22
    if (WEB_DIR / "index.html").is_file():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def _ask_failed(question: str) -> JSONResponse:
    return error_response(500, "ask_failed", GENERIC_MESSAGE, question=question)


def _history_item(row: AskRow) -> dict[str, Any]:
    return {
        "ask_id": row.id,
        "workspace_id": row.workspace_id,
        "question": row.question,
        "as_of": row.as_of,
        "created_at": row.created_at,
        "answer": {**row.answer, "ask_id": row.id},
    }


_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Module-level ``app`` is created on first access (``uvicorn throughline.api.app:app``)."""
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)


__all__ = ["create_app"]
