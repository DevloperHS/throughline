# HTTP API contract

Local only (`127.0.0.1`), JSON, no auth. Base path `/api`. This is the data contract the UI and the other issues build against; field names equal SPEC 6.2. Status column: **implemented** (issue #13) or **planned** (the issue that adds it; the shapes below are the agreed contract, change them only with a DECISIONS row).

| Method and path | Status | Issue |
| --- | --- | --- |
| `GET /api/health` | implemented | #13 |
| `GET /api/workspaces` | implemented | #13 |
| `POST /api/workspaces/{id}/ask` | implemented (`as_of` included) | #13 |
| `GET /api/workspaces/{id}/history` | implemented | #13 |
| `GET /api/asks/{ask_id}` | implemented | #13 |
| `POST /api/workspaces/{id}/sources` (urls, text_items) | implemented | #17, #19 |
| `GET /api/workspaces/{id}/sources`, `GET /api/jobs/{job_id}` | implemented | #17 |
| `POST /api/workspaces/{id}/sources/resume` | implemented | #18 |
| `POST /api/sources/{article_id}/retry`, `PATCH /api/sources/{article_id}` | implemented | #19 |
| `GET /api/quota` | implemented | #18 |
| `GET /api/workspaces/{id}/watches`, `POST /api/workspaces/{id}/watches`, `DELETE /api/workspaces/{id}/watches/{watch_id}` | implemented | #21 |
| `POST /api/workspaces/{id}/refresh?dry_run=true` | implemented | #21, #22 |
| `GET /api/watches/{watch_id}/history` | implemented | #21, #22 |
| `POST /api/brief` (`?format=md`), `GET /api/brief/print` | implemented | #23, #29 |
| `GET /api/benchmark` | implemented | #29 |

Run: `uvicorn throughline.api.app:app --host 127.0.0.1 --port 8000` (`make app`) or `create_app(Settings(...))` in code.

Environment: `THROUGHLINE_DB_PATH` (default `data/app.db`), `THROUGHLINE_GRAPH_BACKEND` (`sqlite` default, or `hydradb`), `THROUGHLINE_MAX_CONCURRENT_ASKS` (default 2), `THROUGHLINE_EVAL` (`1` enables eval routes, none yet). HydraDB settings are in `graph/store.py`.

## Errors

Every error, whatever the status, has this body. `message` is safe to show; it never holds a stack trace, a key, a path or the submitted text of a bad field.

```json
{"error": {"code": "empty_question", "message": "Type a question first."}}
```

| Status | Code | When |
| --- | --- | --- |
| 403 | `workspace_read_only` | adding or editing sources in the built-in workspace |
| 404 | `workspace_not_found`, `ask_not_found`, `source_not_found`, `job_not_found`, `not_found` | unknown id or path |
| 409 | `not_retryable` | retry on a row that is not `failed` or `quota_wait` |
| 422 | `empty_question`, `question_too_long`, `invalid_as_of`, `invalid_request` | empty or blank question, a question over 500 characters (ask and watch), `as_of` not `YYYY-MM-DD`, wrong body |
| 422 | `no_sources`, `too_many_urls` (over 25), `invalid_date`, `text_too_short` | add-sources and edit requests |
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

A list. `article_count` for `builtin_multihop` comes from the raw corpus (`verified: false` when only the cached config value was available); for the writable workspaces (`my` and `demo`) it counts articles with status `ready`. Dates are `YYYY-MM-DD` or `null`. Gold answers are never returned.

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

`state` is `answered` or `abstain` (an `error` state becomes the `ask_failed` error above). An abstain card has `answer: null`, `sources: []` and `abstain: {"reason": "...", "message": "...", "missing_terms": ["..."], "missing": ["..."], "related": [{"title": "...", "outlet": "...", "url": "...", "published_at": "..."}], "note": null}` (`missing` repeats `missing_terms`; `related` has at most 5 items). `changed_since_as_of` (SPEC 6.3, D-125) is `null` unless the body has `compare_now: true` with an `as_of`; then it is `true` or `false` and `newer_sources` lists up to 5 `{title, outlet, url, published_at}` published after the as-of date. A plain date means the whole day (D-126).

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

## Sources, quota and planned endpoints

### POST /api/workspaces/{id}/sources (implemented)

Body: `{"urls": ["https://..."], "text_items": [{"title": "...", "text": "...", "url": null, "outlet": null, "published_at": "2024-03-01"}]}`; either key or both, at most 25 sources in all (422 `too_many_urls`). `feed_url` is not implemented. A read-only workspace answers 403 `workspace_read_only`. Response `202` returns at once, the work runs in the background (D-090):

```json
{"job_id": 3, "state": "queued",
 "articles": [{"article_id": 11, "source_url": "https://...", "status": "queued", "...": "row, see below"}],
 "jobs": [{"job_id": 3, "article_id": 11, "source_url": "https://...", "state": "queued"}]}
```

A URL already in the workspace comes back with `already_added: true` and is not processed. `GET /api/jobs/{job_id}` returns `{"job_id", "workspace_id", "kind", "state": "queued|running|done|failed", "done": bool, "counts": {"ready": 2, "failed": 1}, "in_progress": 0, "error", "articles": [row, ...]}`; poll until `done`.

### GET /api/workspaces/{id}/sources (implemented)

```json
{"items": [{"article_id": 11, "workspace_id": "my", "source_url": "https://...", "title": "...",
            "outlet": "...", "published_at": "2024-03-01T00:00:00+00:00", "date_source": "page",
            "date_warning": null, "date_edit_pending_rewrite": false,
            "status": "ready", "fail_reason": null, "fail_message": null, "retry_hint": null,
            "can_retry": false, "can_paste": false, "note": null, "text_source": "url",
            "entities": 23, "relations": 8, "calls": 0.302, "tokens_in": 1683, "tokens_out": 1023,
            "seconds": 2.09, "cost_usd": 0.0, "stock_calls_estimate": 12.0, "ingested_at": "..."}],
 "totals": {"articles": 3, "calls": 1.0, "tokens_in": 5578, "tokens_out": 3390, "seconds": 6.9,
            "cost_usd": 0.0, "stock_calls_estimate": 44},
 "queued": 0}
```

`status` is `queued`, `fetching`, `extracting`, `writing`, `ready` (added), `failed`, `duplicate` or `quota_wait` (waiting for quota, `fail_reason: "quota_reached"`, not a failure). `fail_reason` is one of `unreachable`, `timed_out`, `http_error`, `blocked_or_paywalled`, `not_html`, `too_large`, `redirected_to_homepage`, `too_short`, `non_english`, `extraction_failed`, `llm_error`, `write_failed`, `interrupted`, `duplicate_content`, `quota_reached`; `fail_message` and `retry_hint` are plain words for the row. `date_source` is `page`, `feed`, `user` or `unknown_today`; for `unknown_today` the date is today and `date_warning` says to edit it. `calls` is this article's share of a packed call (3 articles in one call show about 0.33 each; the totals add up). `stock_calls_estimate` is what the stock pipeline would need for this text (D-093).

### POST /api/sources/{article_id}/retry (implemented)

Failed or `quota_wait` row: `202 {"job_id": 4, "article_id": 11, "state": "queued", "article": row}`; stored text is not fetched again. A `ready` row whose date edit is `date_edit_pending_rewrite` repeats the graph rewrite and returns `200` with the row. Anything else is 409 `not_retryable`.

### PATCH /api/sources/{article_id} (implemented)

Body `{"published_at": "2024-03-01", "text": "...", "title": "..."}` (`published_at` or `text`). A date marks `date_source: "user"` and, for a `ready` article, re-writes it to the graph with its facts on the new date (no model call); it returns `200` with the row. If the graph rewrite fails the row keeps the date and `date_edit_pending_rewrite` is `true`. `text` (at least 80 characters) is the paste fallback for a failed row: it re-queues the row and the response is the row plus `job_id`. Invalid date: 422 `invalid_date`.

### POST /api/workspaces/{id}/sources/resume (implemented)

`202 {"job_id": 5, "queued": 2}`; `job_id` is `null` when nothing waits or quota is still out. The refresh (#20) calls the same `resume_queued` first. Nothing resumes on its own.

### GET /api/quota (implemented)

```json
{"day": "2026-12-14", "calls_used": 1, "cap": 300, "reset_in_seconds": 46578,
 "model": "gemini-3.5-flash-lite", "remaining": 299, "remaining_requests": 196,
 "blocked_by": null, "resets_at": "2026-12-15T08:00:00+00:00",
 "resets_at_ist": "2026-12-15T13:30:00+05:30", "articles_remaining": 588, "pack_size": 3,
 "queued": 0,
 "models": [{"model": "gemini-3.5-flash-lite", "role": "extraction", "eval_pinned": false,
             "rpm": {"used": 0, "limit": 15, "remaining": 15},
             "tpm": {"used": 0, "limit": 250000, "remaining": 250000},
             "rpd": {"used": 301, "limit": 500, "remaining": 199}}]}
```

`calls_used` and `cap` are the ingestion meter (real extraction calls on the Pacific day; cache hits, eval and answer calls do not count). `remaining_requests` is the smaller of the cap left and the model's requests left today; `articles_remaining` is that times the pack size. `blocked_by` is `daily_cap`, `provider_quota`, `no_model` or `null`.

### Watches

`POST /api/workspaces/{id}/watches` body `{"question": "...", "as_of": null}` runs the first check and returns `{"watch_id": 2, "check": <check>}`. `GET .../watches` returns `{"items": [{"watch_id": 2, "question": "...", "created_at": "...", "active": true, "latest": <check|null>, "state": "changed|no_change|needs_review|not_checked_yet"}]}`. `DELETE .../watches/{watch_id}` sets `active=false` and keeps history (204). A check:

```json
{"check_id": 5, "checked_at": "...", "known_at": "...", "verdict": "yes", "verdict_kind": "yes_no",
 "answer_text": "...", "evidence_ids": ["https://..."], "changed": false,
 "new_source_ids": [], "status": "checked"}
```

`GET /api/watches/{watch_id}/history` returns `{"watch_id": 2, "checks": [<check>, ...]}` oldest first; a flip also carries `previous: <check>` and `superseded_note`.

Additive keys (D-120 to D-127): a check also has `watch_id`, `question`, `as_of`, `previous_check_id`, `error` and, when it flipped, `diff`:

```json
{"diff": {"old": {"answer": "No, ...", "verdict": "no", "verdict_kind": "yes_no", "state": "answered", "as_of": null,
                  "checked_at": "...", "sources": [{"n": 1, "title": "...", "outlet": "...", "url": "...", "published_at": "..."}]},
          "new": {"...": "same keys"},
          "caused_by": [{"n": 3, "title": "...", "outlet": "Engadget", "url": "https://...", "published_at": "2023-11-30T14:00:50+00:00"}],
          "explanation": "The answer changed from 'no' to 'yes' after \"...\" (Engadget, 2023-11-30) was added."}}
```

`status` is `checked`, `needs_review`, `not_checked_quota` or `error` (`error` holds a fixed safe message and is never a change). `needs_review` (D-170) means the new answer is a different kind from the previous one (for example yes/no against a named entity, or a long text) so the two cannot be compared by value: `changed` is `false`, there is no `diff`, the plain note "The answer is worded differently; compare the two answers yourself" is in `error`, and the list `state` is `needs_review`. Abstain against an answer is still a change. A `needs_review` check counts as a finished check and is the baseline for the next one. `POST .../watches` returns `already_watching: true` for a question already watched; at most 10 active watches per workspace (422 `too_many_watches`). History items also carry the stored `answer`, and a flip carries `previous` and `superseded_note`.

### POST /api/workspaces/{id}/refresh

`?dry_run=true` returns `{"estimated_calls": 2, "watches": 3, "nothing_new_since": null}` (or `nothing_new_since: "<time>"` with 0 calls). Without `dry_run` it returns `{"checked": 3, "changed": 1, "not_checked_quota": 0, "errors": 0, "nothing_new_since": null, "checks": [<check>, ...]}`; `checks` holds only the watches that were re-asked or could not be. The estimate adds `active_watches` and `not_checked_quota`. A watch is re-asked only when the workspace has changed since its last good check (D-121).

### POST /api/brief

Body `{"workspace_id": "my", "ask_ids": [7], "watch_ids": [2], "include_changes": true, "title": null}` (D-110). Built from stored `ask_history` and `watch_check` rows only: no LLM call, no graph call. Returns `{"filename": "throughline-brief-my-2026-12-15.md", "markdown": "...", "item_count": 2, "generated_at": "..."}`; with `?format=md` it returns `text/markdown` and `Content-Disposition: attachment; filename="throughline-brief-<workspace>-<YYYY-MM-DD>.md"`. 422 `nothing_to_export` when no ids are given, 404 for an unknown workspace, ask or watch (or one from another workspace). `include_changes=false` renders watches as unchanged rows. `GET /api/brief/print?workspace_id=my&ask_ids=7,8&watch_ids=2` returns the same brief as a standalone printable HTML page (inline CSS, no scripts). A rendered sample is in [examples/brief-sample.md](examples/brief-sample.md).

The UI calls the brief like this: `POST /api/brief?format=md` with `{"workspace_id": "my", "ask_ids": [7], "watch_ids": [], "include_changes": true}`, takes the file name from `Content-Disposition`, and links `Print view` to `/api/brief/print?workspace_id=my&ask_ids=7`. It never sends `{ask_id}`.

### GET /api/benchmark (implemented, D-150)

Read-only. Reads `data/results/summary.csv` and `settings.json`; no model call, no graph call, no database. 404 `benchmark_not_found` when the files are missing.

```json
{"model": "gemini-3.1-flash-lite", "mode": "sample", "date": "2026-12-15", "questions": 200, "paired_n": 168,
 "not_run": {"graph": 32, "vector": 31},
 "paired_overall": {"graph_correct": 90, "vector_correct": 80, "both": 65, "graph_only": 25, "vector_only": 15, "p_value": 0.1539},
 "rows": [{"system": "graph", "slice": "overall", "n": 168, "correct": 90, "accuracy": 0.536, "wilson_lo": 0.46, "wilson_hi": 0.609,
           "not_run": 32, "abstain_rate": 0.518, "tokens_in_mean": 6476.6, "wall_p50": 11.86, "wall_p95": 35.09}],
 "honesty_note": "Partial run: 168 of 200 sample questions were completed by both systems ... This is not a claim that the graph beats vector RAG. ...",
 "source": "data/results/summary.csv", "report": "docs/results.md"}
```

`slice` is `overall`, `comparison_query`, `inference_query`, `temporal_query` or `null_query`; rows are ordered overall first, graph before vector. `honesty_note` is built from the stored numbers.

## Hosted copy (D-180 to D-188)

Only with `THROUGHLINE_HOSTED=1`. Every API response also carries `X-Content-Type-Options`, `Referrer-Policy` and a same-origin `Content-Security-Policy`.

- **Key:** send `X-Gemini-Key: <key>` on any request that can need the model. A malformed value is 400 `invalid_key`. The key is used for that request only.
- **Workspaces:** `GET /api/workspaces` returns the shared built-in workspace and the caller's own `user` workspace (id derived from the `tl_session` cookie). Any other workspace id, ask id, job id, source id or watch id answers 404. `my` and `demo` do not exist.
- **Errors:** 403 `key_required` (no key anywhere and the request needs the model), 403 `watch_needs_own_workspace`, 413 `payload_too_large` (256 KB), 429 `rate_limited` (writes, `Retry-After`), 429 `demo_quota_reached`, 422 `too_many_urls` (5).
- **Health:** adds `hosted` and `access: {mode: replay | demo_key | visitor_key, demo_quota, max_urls}`; `provider` is `{available, mode}` only.
- **Ask cost:** a stored example served with no key has `cost.replayed: true` and `cost.source: "Replayed answer from the shipped cache"`.
