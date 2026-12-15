"""Thin repository over the app SQLite database.

One connection per call (WAL mode, short transactions), so the repository is safe to use from
the event loop, worker threads and the job pool without sharing a connection. Row types are
frozen dataclasses; ``None`` means NULL.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TypeVar

from throughline.workspaces import Workspace, load_workspaces, require_writable

SCHEMA_VERSION = 2
SCHEMA_FILE = Path(__file__).with_name("schema.sql")
DEFAULT_DB_PATH = "data/app.db"

T = TypeVar("T")


def default_db_path(env: Mapping[str, str] | None = None) -> str:
    e = os.environ if env is None else env
    return e.get("THROUGHLINE_DB_PATH") or DEFAULT_DB_PATH


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- row types ---------------------------------------------------------------------------
@dataclass(frozen=True)
class WorkspaceRow:
    id: str
    name: str
    kind: str
    read_only: bool
    namespace: str
    min_published: str | None = None
    max_published: str | None = None


@dataclass(frozen=True)
class ArticleRow:
    id: int
    workspace_id: str
    source_url: str
    title: str = ""
    outlet: str | None = None
    author: str | None = None
    published_at: str | None = None
    date_source: str | None = None
    text_hash: str | None = None
    body: str | None = None
    ingested_at: str | None = None
    status: str = "queued"
    fail_reason: str | None = None
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0
    stock_calls_estimate: float | None = None
    extraction_state: str | None = None


@dataclass(frozen=True)
class JobRow:
    id: int
    workspace_id: str
    kind: str
    state: str
    created_at: str
    updated_at: str | None = None
    article_id: int | None = None
    payload: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class WatchRow:
    id: int
    workspace_id: str
    question: str
    created_at: str
    active: bool = True
    as_of: str | None = None


@dataclass(frozen=True)
class WatchCheckRow:
    id: int
    watch_id: int
    checked_at: str
    known_at: str | None = None
    verdict: str | None = None
    verdict_kind: str | None = None
    answer_text: str | None = None
    evidence_ids: list[Any] | None = None
    changed: bool = False
    new_source_ids: list[Any] | None = None
    status: str = "checked"
    answer_json: dict[str, Any] | None = None
    diff_json: dict[str, Any] | None = None
    previous_id: int | None = None
    error: str | None = None
    marker: str | None = None


@dataclass(frozen=True)
class AskRow:
    id: int
    workspace_id: str
    question: str
    as_of: str | None
    answer: dict[str, Any]
    created_at: str


@dataclass(frozen=True)
class LlmCallRow:
    id: int
    ts: float
    provider: str | None = None
    model: str | None = None
    cache_hit: bool = False
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0
    purpose: str | None = None
    workspace_id: str | None = None
    status: str = "ok"


@dataclass(frozen=True)
class QuotaDayRow:
    day: str
    calls_used: int = 0
    cap: int = 0


_BOOL_FIELDS = {"read_only", "active", "changed", "cache_hit"}
_JSON_FIELDS = {"evidence_ids", "new_source_ids"}
_OBJECT_FIELDS = {"answer_json", "diff_json"}  # nullable JSON objects


def _build(cls: type[T], row: sqlite3.Row) -> T:
    values: dict[str, Any] = {}
    for f in fields(cls):  # type: ignore[arg-type]
        if f.name not in row.keys():
            continue
        v = row[f.name]
        if f.name in _BOOL_FIELDS:
            v = bool(v)
        elif f.name in _JSON_FIELDS:
            v = json.loads(v) if v else []
        elif f.name in _OBJECT_FIELDS:
            v = json.loads(v) if v else None
        values[f.name] = v
    return cls(**values)


def _encode(values: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in values.items():
        if (k in _JSON_FIELDS or k in _OBJECT_FIELDS) and not isinstance(v, str) and v is not None:
            v = json.dumps(v, ensure_ascii=False)
        elif isinstance(v, bool):
            v = int(v)
        elif isinstance(v, datetime | date):
            v = v.isoformat()
        out[k] = v
    return out


_WATCH_CHECK_COLUMNS = (
    "id, watch_id, checked_at, known_at, verdict, verdict_kind, answer_text, evidence_ids, "
    "changed, new_source_ids, status"
)


_WATCH_CHECK_ALL = _WATCH_CHECK_COLUMNS.split(", ") + [
    "answer_json",
    "diff_json",
    "previous_id",
    "error",
    "marker",
]


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring a version 1 database to version 2 (watch ``as_of``; watch_check answer, diff,
    previous and error, and the ``error`` status). Existing rows are kept."""
    if "as_of" not in {r["name"] for r in conn.execute("PRAGMA table_info(watch)")}:
        conn.execute("ALTER TABLE watch ADD COLUMN as_of TEXT")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(watch_check)")}
    sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'watch_check'"
    ).fetchone()
    if "answer_json" in cols and "needs_review" in (sql_row["sql"] if sql_row else ""):
        return
    # The CHECK on status cannot be altered in place, so the table is rebuilt (v1 to v2, and
    # again to allow the ``needs_review`` status of D-170). Existing rows are kept.
    conn.execute("ALTER TABLE watch_check RENAME TO watch_check_v1")
    conn.executescript(_watch_check_ddl())
    new_cols = {r["name"] for r in conn.execute("PRAGMA table_info(watch_check)")}
    shared = ", ".join(c for c in _WATCH_CHECK_ALL if c in cols and c in new_cols)
    conn.execute(f"INSERT INTO watch_check ({shared}) SELECT {shared} FROM watch_check_v1")
    conn.execute("DROP TABLE watch_check_v1")


def _watch_check_ddl() -> str:
    text = SCHEMA_FILE.read_text(encoding="utf-8")
    start = text.index("CREATE TABLE IF NOT EXISTS watch_check")
    return text[start : text.index(");", start) + 2]


class Database:
    """Opens connections to the app database and applies the schema (idempotent)."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            try:
                conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.DatabaseError:
                pass
            conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
            _migrate(conn)
            conn.execute(
                "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
                (SCHEMA_VERSION, utc_now()),
            )

    def schema_version(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        return int(row["v"] or 0)


class Repo:
    """Typed insert/get/list/update functions for each table."""

    def __init__(self, db: Database | Path | str) -> None:
        self.db = db if isinstance(db, Database) else Database(db)

    def init(self) -> None:
        self.db.init()

    # --- generic helpers -------------------------------------------------------------
    def _insert(self, table: str, values: Mapping[str, Any]) -> int:
        enc = _encode(values)
        cols = ", ".join(enc)
        marks = ", ".join("?" for _ in enc)
        with self.db.connect() as conn:
            cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(enc.values()))
            return int(cur.lastrowid or 0)

    def _update(self, table: str, key: str, key_value: Any, values: Mapping[str, Any]) -> bool:
        enc = _encode(values)
        if not enc:
            return False
        sets = ", ".join(f"{c} = ?" for c in enc)
        with self.db.connect() as conn:
            cur = conn.execute(
                f"UPDATE {table} SET {sets} WHERE {key} = ?", [*enc.values(), key_value]
            )
            return cur.rowcount > 0

    def _one(self, cls: type[T], sql: str, args: tuple = ()) -> T | None:
        with self.db.connect() as conn:
            row = conn.execute(sql, args).fetchone()
        return _build(cls, row) if row else None

    def _many(self, cls: type[T], sql: str, args: tuple = ()) -> list[T]:
        with self.db.connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [_build(cls, r) for r in rows]

    # --- workspace -------------------------------------------------------------------
    def upsert_workspace(self, ws: Workspace) -> None:
        """Insert or refresh the registry fields; date range of a user workspace is kept."""
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO workspace (id, name, kind, read_only, namespace, min_published,"
                " max_published) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name = excluded.name, kind = excluded.kind,"
                " read_only = excluded.read_only, namespace = excluded.namespace"
                + (
                    ", min_published = excluded.min_published,"
                    " max_published = excluded.max_published"
                    if ws.kind == "builtin"
                    else ""
                ),
                (
                    ws.id,
                    ws.name,
                    ws.kind,
                    int(ws.read_only),
                    ws.namespace,
                    ws.min_published.isoformat() if ws.min_published else None,
                    ws.max_published.isoformat() if ws.max_published else None,
                ),
            )

    def seed_workspaces(self, registry: Mapping[str, Workspace] | None = None) -> None:
        for ws in (registry if registry is not None else load_workspaces()).values():
            self.upsert_workspace(ws)

    def get_workspace(self, workspace_id: str) -> WorkspaceRow | None:
        return self._one(WorkspaceRow, "SELECT * FROM workspace WHERE id = ?", (workspace_id,))

    def list_workspaces(self) -> list[WorkspaceRow]:
        return self._many(WorkspaceRow, "SELECT * FROM workspace ORDER BY kind, id")

    def delete_workspace(self, workspace_id: str) -> None:
        """Remove a user workspace and every row that belongs to it (hosted janitor, D-187)."""
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM watch_check WHERE watch_id IN "
                "(SELECT id FROM watch WHERE workspace_id = ?)",
                (workspace_id,),
            )
            for table in ("watch", "ask_history", "job", "article"):
                conn.execute(f"DELETE FROM {table} WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM workspace WHERE id = ? AND kind = 'user'", (workspace_id,))

    def update_workspace(self, workspace_id: str, **values: Any) -> bool:
        return self._update("workspace", "id", workspace_id, values)

    def refresh_user_range(self, workspace_id: str) -> None:
        """Recompute min and max published date of a workspace from its ready articles."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT MIN(substr(published_at, 1, 10)) AS lo, MAX(substr(published_at, 1, 10))"
                " AS hi FROM article WHERE workspace_id = ? AND status = 'ready'",
                (workspace_id,),
            ).fetchone()
            conn.execute(
                "UPDATE workspace SET min_published = ?, max_published = ? WHERE id = ?",
                (row["lo"], row["hi"], workspace_id),
            )

    def count_articles(self, workspace_id: str, status: str | None = "ready") -> int:
        sql = "SELECT COUNT(*) AS n FROM article WHERE workspace_id = ?"
        args: tuple = (workspace_id,)
        if status is not None:
            sql += " AND status = ?"
            args += (status,)
        with self.db.connect() as conn:
            return int(conn.execute(sql, args).fetchone()["n"])

    # --- article ---------------------------------------------------------------------
    def insert_article(self, workspace: Workspace | WorkspaceRow, **values: Any) -> int:
        """Insert an article row; a read-only workspace raises ReadOnlyWorkspaceError."""
        if workspace.read_only:
            require_writable(_as_ws(workspace))
        return self._insert("article", {**values, "workspace_id": workspace.id})

    def get_article(self, article_id: int) -> ArticleRow | None:
        return self._one(ArticleRow, "SELECT * FROM article WHERE id = ?", (article_id,))

    def get_article_by_url(self, workspace_id: str, url: str) -> ArticleRow | None:
        return self._one(
            ArticleRow,
            "SELECT * FROM article WHERE workspace_id = ? AND source_url = ?",
            (workspace_id, url),
        )

    def list_articles(self, workspace_id: str, status: str | None = None) -> list[ArticleRow]:
        sql = "SELECT * FROM article WHERE workspace_id = ?"
        args: tuple = (workspace_id,)
        if status:
            sql += " AND status = ?"
            args += (status,)
        return self._many(ArticleRow, sql + " ORDER BY id", args)

    def update_article(self, article_id: int, **values: Any) -> bool:
        return self._update("article", "id", article_id, values)

    # --- job -------------------------------------------------------------------------
    def insert_job(self, workspace_id: str, kind: str, **values: Any) -> int:
        values.setdefault("created_at", utc_now())
        return self._insert("job", {"workspace_id": workspace_id, "kind": kind, **values})

    def get_job(self, job_id: int) -> JobRow | None:
        return self._one(JobRow, "SELECT * FROM job WHERE id = ?", (job_id,))

    def list_jobs(self, workspace_id: str, state: str | None = None) -> list[JobRow]:
        sql, args = "SELECT * FROM job WHERE workspace_id = ?", (workspace_id,)
        if state:
            sql, args = sql + " AND state = ?", args + (state,)
        return self._many(JobRow, sql + " ORDER BY id", args)

    def update_job(self, job_id: int, **values: Any) -> bool:
        values.setdefault("updated_at", utc_now())
        return self._update("job", "id", job_id, values)

    # --- watch and checks ------------------------------------------------------------
    def insert_watch(self, workspace_id: str, question: str, as_of: str | None = None) -> int:
        return self._insert(
            "watch",
            {
                "workspace_id": workspace_id,
                "question": question,
                "created_at": utc_now(),
                "as_of": as_of,
            },
        )

    def article_marker(self, workspace_id: str) -> str | None:
        """What a watch check saw of the workspace: newest ``ready`` write time and the count.
        It changes when an article is added or re-written; None for a workspace with none."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT MAX(ingested_at) AS t, COUNT(*) AS n FROM article "
                "WHERE workspace_id = ? AND status = 'ready'",
                (workspace_id,),
            ).fetchone()
        return f"{row['t']}|{row['n']}" if row and row["n"] else None

    def get_watch(self, watch_id: int) -> WatchRow | None:
        return self._one(WatchRow, "SELECT * FROM watch WHERE id = ?", (watch_id,))

    def list_watches(self, workspace_id: str, active_only: bool = False) -> list[WatchRow]:
        sql = "SELECT * FROM watch WHERE workspace_id = ?"
        if active_only:
            sql += " AND active = 1"
        return self._many(WatchRow, sql + " ORDER BY id", (workspace_id,))

    def update_watch(self, watch_id: int, **values: Any) -> bool:
        return self._update("watch", "id", watch_id, values)

    def insert_watch_check(self, watch_id: int, **values: Any) -> int:
        values.setdefault("checked_at", utc_now())
        return self._insert("watch_check", {"watch_id": watch_id, **values})

    def get_watch_check(self, check_id: int) -> WatchCheckRow | None:
        return self._one(WatchCheckRow, "SELECT * FROM watch_check WHERE id = ?", (check_id,))

    def list_watch_checks(self, watch_id: int) -> list[WatchCheckRow]:
        return self._many(
            WatchCheckRow, "SELECT * FROM watch_check WHERE watch_id = ? ORDER BY id", (watch_id,)
        )

    # --- ask history -----------------------------------------------------------------
    def insert_ask(
        self, workspace_id: str, question: str, as_of: str | None, answer: Mapping[str, Any]
    ) -> int:
        return self._insert(
            "ask_history",
            {
                "workspace_id": workspace_id,
                "question": question,
                "as_of": as_of,
                "answer_json": json.dumps(answer, ensure_ascii=False),
                "created_at": utc_now(),
            },
        )

    @staticmethod
    def _ask(row: sqlite3.Row) -> AskRow:
        return AskRow(
            id=row["id"],
            workspace_id=row["workspace_id"],
            question=row["question"],
            as_of=row["as_of"],
            answer=json.loads(row["answer_json"]),
            created_at=row["created_at"],
        )

    def get_ask(self, ask_id: int) -> AskRow | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM ask_history WHERE id = ?", (ask_id,)).fetchone()
        return self._ask(row) if row else None

    def list_asks(
        self, workspace_id: str, limit: int = 50, since: str | None = None
    ) -> list[AskRow]:
        """Newest first. ``since`` keeps rows created at or after that ISO timestamp."""
        sql, args = "SELECT * FROM ask_history WHERE workspace_id = ?", (workspace_id,)
        if since:
            sql, args = sql + " AND created_at >= ?", args + (since,)
        with self.db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", args + (limit,)).fetchall()
        return [self._ask(r) for r in rows]

    # --- llm_call (optional: the JSONL ledger is the source of truth) ---------------
    def insert_llm_call(self, **values: Any) -> int:
        return self._insert("llm_call", values)

    def list_llm_calls(self, limit: int = 100) -> list[LlmCallRow]:
        return self._many(LlmCallRow, "SELECT * FROM llm_call ORDER BY id DESC LIMIT ?", (limit,))

    # --- quota_day -------------------------------------------------------------------
    def get_quota_day(self, day: str) -> QuotaDayRow | None:
        return self._one(QuotaDayRow, "SELECT * FROM quota_day WHERE day = ?", (day,))

    def add_quota_calls(self, day: str, calls: int, cap: int) -> QuotaDayRow:
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO quota_day (day, calls_used, cap) VALUES (?, ?, ?) "
                "ON CONFLICT(day) DO UPDATE SET calls_used = calls_used + excluded.calls_used,"
                " cap = excluded.cap",
                (day, calls, cap),
            )
        row = self.get_quota_day(day)
        assert row is not None
        return row

    def list_quota_days(self, limit: int = 30) -> list[QuotaDayRow]:
        return self._many(
            QuotaDayRow, "SELECT * FROM quota_day ORDER BY day DESC LIMIT ?", (limit,)
        )


def _as_ws(row: Workspace | WorkspaceRow) -> Workspace:
    if isinstance(row, Workspace):
        return row
    return Workspace(
        id=row.id, name=row.name, kind=row.kind, read_only=row.read_only, namespace=row.namespace
    )
