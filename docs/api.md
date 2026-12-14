# HTTP API contract

Local only (`127.0.0.1`), JSON, no auth. Base path `/api`. This is the data contract the UI and the other issues build against; field names equal SPEC 6.2. Status column: **implemented** (issue #13) or **planned** (the issue that adds it; the shapes below are the agreed contract, change them only with a DECISIONS row).

| Method and path | Status | Issue |
| --- | --- | --- |
| `GET /api/health` | implemented | #13 |
| `GET /api/workspaces` | implemented | #13 |
| `POST /api/workspaces/{id}/ask` | implemented (`as_of` included) | #13 |
| `GET /api/workspaces/{id}/history` | implemented | #13 |
| `GET /api/asks/{ask_id}` | implemented | #13 |
| `POST /api/workspaces/{id}/sources` | planned | #17 |
| `GET /api/workspaces/{id}/sources` | planned | #17 |
| `POST /api/sources/{article_id}/retry`, `PATCH /api/sources/{article_id}` | planned | #17 |
| `GET /api/quota` | planned | #17 |
| `GET /api/workspaces/{id}/watches`, `POST /api/workspaces/{id}/watches`, `DELETE /api/workspaces/{id}/watches/{watch_id}` | planned | #20 |
| `POST /api/workspaces/{id}/refresh?dry_run=true` | planned | #20 |
| `GET /api/watches/{watch_id}/history` | planned | #20 |
| `POST /api/brief` | implemented | #23 |

Run: `uvicorn throughline.api.app:app --host 127.0.0.1 --port 8000` (`make app`) or `create_app(Settings(...))` in code.

Environment: `THROUGHLINE_DB_PATH` (default `data/app.db`), `THROUGHLINE_GRAPH_BACKEND` (`sqlite` default, or `hydradb`), `THROUGHLINE_MAX_CONCURRENT_ASKS` (default 2), `THROUGHLINE_EVAL` (`1` enables eval routes, none yet). HydraDB settings are in `graph/store.py`.

## Errors

Every error, whatever the status, has this body. `message` is safe to show; it never holds a stack trace, a key, a path or the submitted text of a bad field.

```json
{"error": {"code": "empty_question", "message": "Type a question first."}}
```

| Status | Code | When |
| --- | --- | --- |
| 404 | `workspace_not_found`, `ask_not_found`, `not_found` | unknown id or path |
| 422 | `empty_question`, `invalid_as_of`, `invalid_request` | empty or blank question, `as_of` not `YYYY-MM-DD`, wrong body |
| 500 | `ask_failed` | the ask pipeline failed (provider, graph); body also carries `question` so the UI keeps it. The failed ask is not stored |
| 500 | `internal_error` | anything else |

```json
{"error": {"code": "ask_failed", "message": "Something failed, try again.", "question": "Who is the CEO of Synapse?"}}
```

## GET /api/health (implemented)

`status` is `ok`, or `degraded` when the graph cannot be opened within 8 s (`degraded_reason` is then an exception class name, never a message).

```json
{
  "status": "ok", "version": "0.1.0", "degraded": false, "degraded_reason": null,
  "graph": {"backend": "hydradb", "open": ["builtin_multihop"]},
  "eval_enabled": false, "max_concurrent_asks": 2, "started_at": "2026-12-15T05:00:00+00:00",
  "provider": {
    "available": true,
    "ledger": {"calls": 2, "by_status": {"ok": 2}, "cache_hits": 0, "tokens_in": 6870,
               "tokens_out": 69, "cached_tokens": 0, "wait_seconds": 0.0,
               "p50_seconds": 4.69, "p95_seconds": 6.04},
    "quota": [{"model": "gemini-3.5-flash-lite", "used_today": 303, "cap": 500, "reset_in_seconds": 47571}]
  }
}
```

## GET /api/workspaces (implemented)

A list. `article_count` for `builtin_multihop` comes from the raw corpus (`verified: false` when only the cached config value was available); for `my` it counts articles with status `ready`. Dates are `YYYY-MM-DD` or `null`. Gold answers are never returned.

```json
[
  {"id": "builtin_multihop", "name": "MultiHop-RAG news (built-in)", "kind": "builtin",
   "read_only": true, "article_count": 609, "min_published": "2023-09-26",
   "max_published": "2023-12-25", "verified": true,
   "examples": [{"question": "...", "question_type": "comparison_query"}]},
  {"id": "my", "name": "My workspace", "kind": "user", "read_only": false,
   "article_count": 0, "min_published": null, "max_published": null, "verified": true,
   "examples": []}
]
```

## POST /api/workspaces/{id}/ask (implemented)

Request: `{"question": "...", "as_of": "2023-11-01"}`. `as_of` is optional and must be `YYYY-MM-DD`. The question is trimmed. Up to `THROUGHLINE_MAX_CONCURRENT_ASKS` asks run at once; the rest wait. Response: the SPEC 6.2 answer plus `ask_id` (also stored in `ask_history`).

```json
{
  "ask_id": 7,
  "question": "Who is the CEO of Synapse?", "workspace_id": "builtin_multihop",
  "as_of": null, "known_at": null, "generated_at": "2026-12-15T05:00:41+00:00",
  "state": "answered",
  "answer": "Sankaet Pathak ... [2].",
  "verdict": {"kind": "entity", "value": "sankaet pathak"},
  "path": [{"from": "Synapse", "relation": "CEO_OF", "date": "2023-10-08", "to": "Sankaet Pathak",
            "sources": [2], "reversed": false}],
  "path_truncated": false, "path_all": [], "path_reason": null,
  "sources": [{"n": 2, "title": "...", "outlet": "TechCrunch", "url": "https://...",
               "published_at": "2023-10-08T14:16:01+00:00", "passage": "...",
               "kind": "passage", "how": "source_ids"}],
  "citation_check": {"passed": true, "problems": [], "retried": false, "checked": true},
  "answerable_verdict": null,
  "abstain": null,
  "cost": {"calls": 2, "tokens_in": 6870, "tokens_out": 69, "seconds": 18.6, "llm_seconds": 9.4,
           "cache_hit": false, "spent_usd": 0.0, "list_price_usd": null,
           "model": "gemini-3.5-flash-lite", "prompt_version": "answer.v1"},
  "evidence_hash": "...", "evidence_urls": ["https://..."],
  "context": {"retrieved": 20, "usable": 12, "shown": 9, "est_tokens": 3900},
  "error": null
}
```

`state` is `answered` or `abstain` (an `error` state becomes the `ask_failed` error above). An abstain card has `answer: null`, `sources: []` and `abstain: {"reason": "...", "message": "...", "missing_terms": ["..."], "missing": ["..."], "related": [{"title": "...", "outlet": "...", "url": "...", "published_at": "..."}], "note": null}` (`missing` repeats `missing_terms`; `related` has at most 5 items). `changed_since_as_of` (SPEC 6.3) is not returned yet: it arrives with the as-of slider issue as an added top-level key.

## GET /api/workspaces/{id}/history (implemented)

Newest first. Query: `limit` (default 50, max 200), `session=true` to keep only asks since the server started (`started_at` in health). Each item holds the stored answer; reading it never calls the model or the graph.

```json
{"workspace_id": "my", "items": [
  {"ask_id": 7, "workspace_id": "my", "question": "...", "as_of": null,
   "created_at": "2026-12-15T05:00:41+00:00", "answer": {"ask_id": 7, "state": "answered", "...": "..."}}
]}
```

## GET /api/asks/{ask_id} (implemented)

One item exactly as in `history.items`. 404 `ask_not_found` if unknown.

## Planned endpoints (contract)

### POST /api/workspaces/{id}/sources

Body is exactly one of `{"urls": ["https://..."]}`, `{"feed_url": "https://..."}`, `{"title": "...", "date": "2024-03-01", "text": "..."}`. A read-only workspace answers 403 `read_only`. Response `202`:

```json
{"jobs": [{"job_id": 3, "article_id": 11, "source_url": "https://...", "state": "queued"}]}
```

### GET /api/workspaces/{id}/sources

```json
{"items": [{"article_id": 11, "source_url": "https://...", "title": "...", "outlet": "...",
            "published_at": "2024-03-01T00:00:00+00:00", "date_source": "page",
            "status": "ready", "fail_reason": null, "calls": 1, "tokens_in": 2100,
            "tokens_out": 180, "seconds": 3.2, "stock_calls_estimate": 4.0}]}
```

`status` is one of `queued`, `fetching`, `extracting`, `ready`, `failed`, `quota_wait`.

### POST /api/sources/{article_id}/retry and PATCH /api/sources/{article_id}

Retry returns `{"job_id": 4, "article_id": 11, "state": "queued"}`. PATCH body `{"published_at": "2024-03-01", "text": "..."}` (either key) edits the date and/or pasted text and re-queues; it returns the row as in `sources` items.

### GET /api/quota

```json
{"day": "2026-12-15", "calls_used": 303, "cap": 500, "reset_in_seconds": 47571, "model": "gemini-3.5-flash-lite"}
```

### Watches

`POST /api/workspaces/{id}/watches` body `{"question": "...", "as_of": null}` runs the first check and returns `{"watch_id": 2, "check": <check>}`. `GET .../watches` returns `{"items": [{"watch_id": 2, "question": "...", "created_at": "...", "active": true, "latest": <check|null>, "state": "changed|no_change|not_checked_yet"}]}`. `DELETE .../watches/{watch_id}` sets `active=false` and keeps history (204). A check:

```json
{"check_id": 5, "checked_at": "...", "known_at": "...", "verdict": "yes", "verdict_kind": "yes_no",
 "answer_text": "...", "evidence_ids": ["https://..."], "changed": false,
 "new_source_ids": [], "status": "checked"}
```

`GET /api/watches/{watch_id}/history` returns `{"watch_id": 2, "checks": [<check>, ...]}` oldest first; a flip also carries `previous: <check>` and `superseded_note`.

### POST /api/workspaces/{id}/refresh

`?dry_run=true` returns `{"estimated_calls": 2, "watches": 3, "nothing_new_since": null}` (or `nothing_new_since: "<time>"` with 0 calls). Without `dry_run` it returns `{"checked": 3, "changed": 1, "not_checked_quota": 0, "checks": [<check>, ...]}`.

### POST /api/brief

Body `{"workspace_id": "my", "ask_ids": [7], "watch_ids": [2], "include_changes": true, "title": null}` (D-110). Built from stored `ask_history` and `watch_check` rows only: no LLM call, no graph call. Returns `{"filename": "throughline-brief-my-2026-12-15.md", "markdown": "...", "item_count": 2, "generated_at": "..."}`; with `?format=md` it returns `text/markdown` and `Content-Disposition: attachment; filename="throughline-brief-<workspace>-<YYYY-MM-DD>.md"`. 422 `nothing_to_export` when no ids are given, 404 for an unknown workspace, ask or watch (or one from another workspace). `include_changes=false` renders watches as unchanged rows. `GET /api/brief/print?workspace_id=my&ask_ids=7,8&watch_ids=2` returns the same brief as a standalone printable HTML page (inline CSS, no scripts). A rendered sample is in [examples/brief-sample.md](examples/brief-sample.md).
