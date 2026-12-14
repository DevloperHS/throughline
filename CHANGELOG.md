# Changelog

## Unreleased

- docs: PRD, spec, requirements matrix, roadmap, decision log.
- ci: lint, tests, docs gate, commit hygiene.
- chore: Python package scaffold with health endpoint.
- chore(hydradb): local HydraDB start script and write/read-back check (#3).
- chore(config): provider limits from AI Studio and model roles (#2).
- ci: fail when `.env.example` contains a secret value.
- feat(llm): LLM client with disk cache, token bucket, call ledger, Gemini adapter and scripted fake provider (#4).
- feat(graph): SelfGraph pin as the `graph` extra, fixed schema, store factory with per-workspace namespaces, batching helper and verified SelfGraph notes (#5).
- feat(ingest): MultiHop-RAG fetch script with pinned sha256, corpus and query loaders, workspace registry (read-only built-in and writable "My workspace"), example questions, `config/workspaces.toml` and `NOTICE` (#6).
- feat(ingest): hybrid extractor with spaCy candidates, one packed LLM call per up to 3 articles, quote-checked relations, per-article cost shares and stock-call estimate; extraction prompt `extract.v2`; LLM client `cache_scope` for the built-in workspace (#7).
- feat(graph): graph writer (`write_article`, `write_articles`) storing each article as passages plus dated, evidence-backed relations in one `insert.text(..., facts=...)` call, with read-only and namespace guards, idempotent re-add, replace on changed text, source recovery for `as_of` reads, and `scripts/write_sample.py` (#8).
- fix(hydradb): start script restarts an existing container instead of recreating it (D-036).
- feat(ingest): built-in ingest job `python -m throughline.ingest.builtin` (`make ingest`): packs of 3 in corpus order, resumable from `.cache/ingest_builtin_done.json`, `--dry-run`, stops on a 429/503 storm or more than 5% failed articles, writes `data/results/ingest_builtin_summary.json` (#9).
- feat(answer): answer pipeline `throughline.answer.ask` (check answerable, numbered retrieval with `as_of`/`known_at`, one answer call, word-level citation check with one retry, path over cited relations, verdict normaliser, cost fields, evidence hash), `config/answer.toml`, prompt `answer.v1`, source catalogs and `scripts/ask_sample.py` (#11).
- feat(answer): eval pinned to `gemini-3.1-flash-lite`, answer role chain on the Flash-Lite models with Gemma last, optional `check_answerable` gate (off by default), evidence context raised to 4,000 tokens (6 passages), eval sample 200 (#52).
- feat(ingest): URL fetch with SSRF guard, size and redirect caps and HTML cache, article extraction (trafilatura, readability fallback), date picker (page, feed, user, unknown_today), URL normalisation, `scripts/fetch_check.py`, `fetch` extra and `docs/limits.md` (#16).
- feat(api): app database with every SPEC 5 table, repository, `create_app` factory, `/api/health`, `/api/workspaces`, ask with `as_of`, history and replay, safe error shape, ask concurrency limit, `docs/api.md` contract (#13).
- feat(eval): eval harness: seeded stratified sample (`data/sample_ids.json`, 200 plus a 30-question dev draw, `config/eval.toml`), scorer per MultiHop-RAG answer formats, graph and vector RAG baseline systems (bge-small via fastembed, same chunker, budget, prompt and model), resumable runner with `--fresh` and `--cache-root`, report with Wilson intervals and uncached latency, `make eval`, `eval-full`, `eval-fresh`, `eval-dev`, `eval-index`; `numpy` added to the `dev` and `eval` extras for the vector tests (#30, #31).
- feat(brief): evidence brief Markdown export `POST /api/brief` (and `?format=md`, `GET /api/brief/print`), deterministic renderer `throughline.brief.render_brief` with golden file, citation warnings, abstain and watch-change sections, sample in `docs/examples/brief-sample.md` (#23).
- feat(web): single-page UI (ask box, answer card with citation chips, path, sources, cost footer, history, watchlist and brief hooks that degrade on 404) and abstain payload with `missing_terms` and up to 5 related articles (#14, #15, #12).
- feat(ingest): add-sources pipeline for My workspace (URL or pasted text, dedupe, fetch, extract, packed extraction, graph write, per-article status, reasons and cost), background jobs, daily extraction cap and quota meter with queue on cap and resume, retry, paste fallback and editable date that re-dates stored facts; `config/ingest.toml`, `GET /api/quota`, `RateLimiter.usage` (#17, #18, #19).
- feat(watch): watchlist (save, persist, refresh with dry run and quota limit, verdict diff, old-versus-new payload with causing sources), as-of slider with `changed_since_as_of`, and whole-day as-of cutoff (#21, #22, #24).
- feat(eval): benchmark results on the seeded sample: 168 of 200 questions completed by both systems (graph 90/168, vector 80/168, exact McNemar p=0.154), the pinned model's daily quota ran out for the rest; report counts quota-exhausted rows as `not_run` and adds a paired view with an exact McNemar test, `not_run.txt` and coverage in the header; committed answer cache `cache/eval/` (3.1 MB) and `data/results/`, `docs/results.md`, replay verifier `scripts/verify_replay.{py,sh}` and `make eval-replay`, `scripts/check_results.py` (#32, #34).
