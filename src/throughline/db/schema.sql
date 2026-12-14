-- App database schema (SPEC 5). Every statement is idempotent; versions live in schema_version.

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspace (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('builtin', 'user')),
    read_only INTEGER NOT NULL DEFAULT 0,
    namespace TEXT NOT NULL UNIQUE,
    min_published TEXT,
    max_published TEXT
);

CREATE TABLE IF NOT EXISTS article (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL REFERENCES workspace(id),
    source_url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    outlet TEXT,
    author TEXT,
    published_at TEXT,
    date_source TEXT CHECK (date_source IS NULL
        OR date_source IN ('page', 'feed', 'user', 'unknown_today')),
    text_hash TEXT,
    body TEXT,
    ingested_at TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    fail_reason TEXT,
    calls INTEGER NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    seconds REAL NOT NULL DEFAULT 0,
    stock_calls_estimate REAL,
    extraction_state TEXT,
    UNIQUE (workspace_id, source_url)
);
CREATE INDEX IF NOT EXISTS idx_article_ws_status ON article(workspace_id, status);

CREATE TABLE IF NOT EXISTS job (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL REFERENCES workspace(id),
    kind TEXT NOT NULL CHECK (kind IN ('add_url', 'add_text', 'add_feed', 'refresh')),
    state TEXT NOT NULL DEFAULT 'queued',
    created_at TEXT NOT NULL,
    updated_at TEXT,
    article_id INTEGER REFERENCES article(id),
    payload TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS watch (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL REFERENCES workspace(id),
    question TEXT NOT NULL,
    created_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    as_of TEXT
);

CREATE TABLE IF NOT EXISTS watch_check (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    watch_id INTEGER NOT NULL REFERENCES watch(id),
    checked_at TEXT NOT NULL,
    known_at TEXT,
    verdict TEXT,
    verdict_kind TEXT CHECK (verdict_kind IS NULL
        OR verdict_kind IN ('yes_no', 'entity', 'abstain', 'before_after', 'text')),
    answer_text TEXT,
    evidence_ids TEXT NOT NULL DEFAULT '[]',
    changed INTEGER NOT NULL DEFAULT 0,
    new_source_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'checked'
        CHECK (status IN ('checked', 'not_checked_quota', 'error', 'needs_review')),
    answer_json TEXT,
    diff_json TEXT,
    previous_id INTEGER,
    error TEXT,
    marker TEXT
);

CREATE TABLE IF NOT EXISTS ask_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL REFERENCES workspace(id),
    question TEXT NOT NULL,
    as_of TEXT,
    answer_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ask_ws ON ask_history(workspace_id, id);

CREATE TABLE IF NOT EXISTS llm_call (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    provider TEXT,
    model TEXT,
    cache_hit INTEGER NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    seconds REAL NOT NULL DEFAULT 0,
    purpose TEXT,
    workspace_id TEXT,
    status TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', '429', 'error'))
);

CREATE TABLE IF NOT EXISTS quota_day (
    day TEXT PRIMARY KEY,
    calls_used INTEGER NOT NULL DEFAULT 0,
    cap INTEGER NOT NULL DEFAULT 0
);
