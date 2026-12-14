# Throughline spec

Status: draft v0.1, 2026-12-14. Source: [prd.md](prd.md) (v3). Where this file and the PRD disagree, this file wins and the change is logged in [DECISIONS.md](DECISIONS.md).

Hackathon: Prove It, the HydraDB Hackathon. Deadline **Dec 15, 2026, 9:00 AM IST**. One builder (Harsh). Every requirement has an ID in [REQUIREMENTS.md](REQUIREMENTS.md); every issue names the IDs it proves. Order of work and dependencies: [ROADMAP.md](ROADMAP.md).

Facts that come from outside this repo (HydraDB, SelfGraph, free-tier limits) are cited in the PRD. Anything not confirmed is tagged **(unverified)** and has a spike or measurement issue that settles it. Function names of SelfGraph below (`check_answerable`, `check_citations`, `as_of`, `known_at`, `numbered`) are taken from the PRD's links; issue #5 confirms the real signatures before anything depends on them.

## 1. The product in one paragraph

An analyst points Throughline at their own sources (article URLs or an RSS feed). They ask questions in plain English. Each answer comes from a versioned graph of facts, and it shows the chain of connections that led to it, numbered citations to the exact articles, and a citation check. If the sources do not say, it says "Insufficient information in these sources" instead of guessing. The analyst can **watch** a question. When they add newer articles and press Refresh, any watched question whose answer changed is flagged with old versus new and the article that caused it. Any answer exports as a dated Markdown evidence brief. A benchmark on a built-in news workspace (MultiHop-RAG, 609 articles) shows how the graph compares with ordinary vector search, with cost and speed per question. The whole thing runs on free tiers: $0.

**Wedge: trust.** Every answer is checkable. **Why people return:** a watched question is a standing job that never finishes.

## 2. Scope

In scope (build order = priority = cut order from the bottom):

1. Built-in workspace ingest (609 articles).
2. Ask, answer card, path, numbered sources, citation check, abstain.
3. Bring-your-own sources (URLs; feed is cuttable).
4. Watched questions with refresh and old-vs-new.
5. Markdown evidence brief.
6. As-of date slider.
7. Eval harness and vector baseline.
8. Limits ledger.
9. README, write-up, demo video, X article draft.
10. Stretch: RSS, print view, static replay site, conflict badge.

Non-goals (from the PRD): no auth, accounts, sharing or billing; no paywall bypass, login scraping, JavaScript rendering or crawling; no background scheduler (manual Refresh only); no ontology editor; no paid service; no claim of beating RAG on every question type; no posting or submitting by tooling (Harsh submits).

## 3. Constraints: $0 stack

Hard rule: nothing is paid and no card is charged. Anything needing a card is a fallback **only with Harsh's explicit ok**.

| Piece | Choice | Fallback |
| --- | --- | --- |
| LLM (extraction + answers) | Gemini API free tier, limits read from AI Studio on Dec 14 (`config/providers.toml`). Extraction: `gemini-3.5-flash-lite` (15 RPM, 250K TPM, 500 RPD). Product answers: chain `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, then `gemma-4-31b-it` (30 RPM, **16K TPM**, 14.4K RPD) as last resort. Eval and benchmark answers: pinned `gemini-3.1-flash-lite` (15 RPM, 250K TPM, **500 RPD**, own quota) (D-047) | Extraction: `gemini-3.1-flash-lite`, then Gemma. Last resorts: Cloudflare Workers AI (10,000 neurons/day), OpenRouter `:free` (50 RPD) |
| Embeddings (baseline only) | bge-small-en-v1.5 via fastembed on the box CPU. Measured: 500 chunks in 21.9 s | Gemini Embedding 2 free |
| Graph store | HydraDB 0.5.0 via Docker on the box (needs Harsh's ok to install Docker) | GitHub Codespaces; dev always on SelfGraph `SQLiteStore` |
| Graph retrieval | SelfGraph BM25 seeds plus graph walk, no embeddings | none |
| Demo hosting | Local live demo for the video. Static replay site on Cloudflare Pages is optional | none |

Quota clocks (IST): Gemini daily requests reset 1:30 PM IST, so only one day's allowance is usable before the deadline. Cloudflare resets 5:30 AM IST.

### LLM call budget

- Stock SelfGraph LLM extraction = 4 calls per 512-token chunk. On this corpus that is 3,735 chunks = **14,940 calls**: does not fit any free tier.
- **Chosen: 1 extraction call per article**, packed 3 articles per call on Flash-Lite for the built-in workspace: about 203 calls, about 14 min at 15 RPM, about 9K tokens a call (inside 250K TPM and 500 RPD). On Gemma the same job is limited by 16K TPM to about 5 articles a minute, about 2 hours. Stock would need about 24.5 calls per article on average (computed in the PRD).
- Answers: eval is pinned to `gemini-3.1-flash-lite` (D-047): 250K TPM allows a 4,000 to 6,000 token context, but **500 requests a day** is the limit. Sample of 200 questions × 2 systems = 400 calls, plus the 30-question dev draw × 2 = 60: about 460 calls, inside one day's 500 (no retries to spare, so reruns replay the committed cache). Calls take about 1.5 to 6 s. The first real run on Gemma 4 31B (16K TPM, context held to 1.6K tokens, 70 to 130 s per ask) answered 0 of 9 answerable questions, which is why Gemma is only the last resort. Full set 2,556 × 2 = 5,112 calls does not fit one day: best effort over several quota days.
- User ingestion has a daily cap (default 150 calls). The eval cache is committed first, so demo-time ingestion never spends eval quota.

## 4. Architecture

```
 Browser (web/)  ── HTTP/JSON ──►  API (FastAPI)  ──►  Services
 vanilla JS, no build                                    ├─ ingest   fetch → extract → analyse → write
                                                         ├─ answer   answerable → retrieve → answer → check
                                                         ├─ watch    save → refresh → diff
                                                         ├─ brief    render Markdown
                                                         └─ eval     sample → run both systems → report
                                   Shared infrastructure:
                                   ├─ llm/     provider adapters, token bucket, disk cache, call ledger
                                   ├─ graph/   store factory (SQLite dev, HydraDB prod), workspace namespaces
                                   └─ db/      app SQLite: workspaces, articles, jobs, watches, checks, ledger index
```

Rules that keep it small:

- **One LLM entry point.** Every model call goes through `llm.client.complete()`. It is the only place that touches the network, caches, counts tokens and rate-limits. Eval and product use the same function with different cache directories.
- **Code decides, the model words.** Importance, dates, verdict comparison and path building are code. The model extracts relations at ingest and writes the short answer at query time.
- **One namespace per workspace.** User data never shares a namespace with benchmark data. No deletes: rebuild a workspace by dropping it and re-adding from cache.
- **No background work.** Jobs run in a thread pool started by the API process; there is no scheduler.

### Repo layout

```
src/throughline/
  config.py            settings from env + config/*.toml
  llm/                 client.py, cache.py, bucket.py, ledger.py, providers/
  graph/               store.py (factory), schema.py, writer.py, retrieve.py
  ingest/              fetch.py, extract_text.py, dates.py, candidates.py, analyse.py, pipeline.py, rss.py, jobs.py
  answer/              pipeline.py, prompts.py, citations.py, abstain.py, path.py
  watch/               service.py, diff.py
  brief/               render.py
  eval/                sample.py, systems/ (graph.py, vector.py), runner.py, report.py
  api/                 app.py, routes/*.py, models.py
  db/                  schema.sql, repo.py
  prompts/             versioned prompt templates (frozen before eval)
web/                   index.html, app.js, styles.css (no build step)
config/                providers.toml, workspaces.toml, eval.toml
cache/eval/            committed LLM cache for the benchmark workspace
data/                  sample_ids.json, results/ (committed eval outputs)
tests/                 unit/, integration/, fixtures/
docs/                  SPEC.md, REQUIREMENTS.md, DECISIONS.md, ROADMAP.md, limits.md, prd.md
.github/               workflows/ci.yml, ISSUE_TEMPLATE/, pull_request_template.md, CODEOWNERS
```

`.cache/` (gitignored) holds user-workspace LLM cache and fetched HTML. `cache/eval/` is committed.

## 5. Data model

App database (SQLite, file `data/app.db`, gitignored). Names are working names; the first issue that needs a table finalises it.

| Table | Key fields |
| --- | --- |
| `workspace` | `id`, `name`, `kind` (`builtin` \| `user`), `read_only`, `namespace`, `min_published`, `max_published` |
| `article` | `id`, `workspace_id`, `source_url` (the source id), `title`, `outlet`, `published_at`, `date_source` (`page` \| `feed` \| `user` \| `unknown_today`), `text_hash`, `ingested_at`, `status`, `fail_reason`, `calls`, `tokens_in`, `tokens_out`, `seconds`, `stock_calls_estimate` |
| `job` | `id`, `workspace_id`, `kind` (`add_url` \| `add_text` \| `add_feed` \| `refresh`), `state`, `created_at` |
| `watch` | `id`, `workspace_id`, `question`, `created_at`, `active` |
| `watch_check` | `id`, `watch_id`, `checked_at`, `known_at`, `verdict`, `verdict_kind` (`yes_no` \| `entity` \| `abstain`), `answer_text`, `evidence_ids` (JSON), `changed` (bool), `new_source_ids` (JSON), `status` (`checked` \| `not_checked_quota`) |
| `ask_history` | `id`, `workspace_id`, `question`, `as_of`, `answer_json`, `created_at` |
| `llm_call` | `id`, `ts`, `provider`, `model`, `cache_hit`, `tokens_in`, `tokens_out`, `seconds`, `purpose`, `workspace_id`, `status` (`ok` \| `429` \| `error`) |
| `quota_day` | `day` (provider reset day), `calls_used`, `cap` |

Graph (SelfGraph, in the workspace namespace):

- Entities: typed (person, organization, product, place, law, event, other). Slug ids like `organization:amazon`.
- Relations: typed edges with an event time = article published date and a source id = article URL.
- Facts carry the supporting quote and the article id, so the answer card can show the passage.
- Facts carry the article URL as `source_id`. A supporting passage is returned only when the writer stores the article text with `insert.text(text, source_id=url, facts=...)`; a relation `evidence` quote written through `insert.facts` is not returned by `retrieve` (verified, see `docs/selfgraph-notes.md`).
- Schema is small and fixed (`graph/schema.py`). A single-value type (`CEO_OF`: `to.max_count=1`, `WORKS_AT`: `from.max_count=1`) supersedes an older fact only when the graph runs with `contradiction="supersede"` (our `open_graph` sets it); the default `warn` keeps both. Flips do not depend on it.

## 6. Pipelines

### 6.1 Ingest (one article)

Stages and the status shown to the user: `queued → fetching → extracting → analysing → added`, or `failed` with a reason.

1. **Fetch** (`ingest/fetch.py`): plain HTTP GET, timeout 15 s, max 5 MB, follow at most 5 redirects, desktop user-agent string identifying the tool. No JavaScript, no login, no paywall bypass. Save raw HTML to `.cache/html/<sha256(url)>.html` so demos replay offline.
2. **Extract text and metadata** (`extract_text.py`): trafilatura for body, title, outlet, published date. Fallback readability-lxml.
3. **Date** (`dates.py`): order of trust: page metadata → RSS entry → user value → `unknown_today` (flagged, editable).
4. **Candidates** (`candidates.py`): spaCy NER for entity candidates, about 0.3 s per article.
5. **Analyse** (`analyse.py`): **one** LLM call per article. Input: title, date, text (truncated to a configured token budget), candidate entities. Output: JSON of entities, typed relations, and event dates, each relation with a short supporting quote. Strict JSON schema; one repair retry costs a counted call.
6. **Write** (`graph/writer.py`): facts into the workspace namespace with `event_time` = published date, source id = URL, batches under 1,000 relations (HydraDB issue #1476, `graph/batching.py:split_facts`), no empty filters (#1478, `require_filters`). Article text goes in through `insert.text(text, source_id=url, facts=..., event_time=...)` so passages exist.
7. **Record**: article row with calls, tokens, seconds and `stock_calls_estimate` (chunks × 4 computed per article).

Failure reasons (enum, shown in plain words): `unreachable`, `timed_out`, `blocked_or_paywalled`, `not_html`, `too_short`, `too_large`, `duplicate_url`, `duplicate_content`, `redirected_to_homepage`, `non_english`, `extraction_failed`, `quota_reached` (queued, not failed), `llm_error`.

One failure never stops other URLs. Re-adding a URL is a no-op (cache hit, 0 calls).

### 6.2 Answer

`answer/pipeline.py`, one function `ask(workspace, question, as_of=None, known_at=None)`:

1. **Answerable?** `await graph.check_answerable(question, as_of=..., known_at=...)`. Verdict `not_answerable` → abstain (6.5), 0 LLM calls. `partial` and `uncertain` are policy for the answer issue. Real verdicts: `answerable | partial | uncertain | not_answerable`.
2. **Retrieve** `await graph.retrieve(q, numbered=True, as_of=..., known_at=...)`; `known_at` when reproducing an old check. BM25 seeds plus graph walk. `result.evidence` is the ordered list `{n, kind, id, text, source_id, source_version, source_ids}`; `source_id` is the article URL and a `passage` record holds the quoted text. With `as_of` earlier than the write time a relation record has empty `source_ids`: attribute sources from the app DB for those.
3. **Answer**: one LLM call. Prompt asks for 1 to 3 sentences, Yes/No or an entity name when the question is of that kind, every factual sentence ending with `[n]`. Temperature 0, thinking off, max output tokens from config.
4. **Citation check**: `await graph.check_citations(answer, result)` (no LLM, word-level: cite passages, a paraphrase of a relation line fails, negation is not understood). Any uncited, unknown or unsupported sentence → retry once (a second counted call). Still failing → return the answer with `citation_check: failed` and the list of sentences. Never silently passes.
5. **Path** (`path.py`): from the question's seed entities to the entities named in the answer, by shortest path over cited relations. Each hop: relation, date, supporting source numbers. More than 8 nodes → top 8 plus `show_all`.
6. **Verdict** (for watches): code derives a normalised verdict from the answer: `yes`, `no`, an entity name (lowercased, trimmed), or `abstain`.
7. **Cost**: tokens in/out, seconds, calls, `$0.00 spent`, list-price equivalent from config.

Response shape (API):

```json
{
  "question": "...", "workspace_id": "...", "as_of": "2023-11-01", "generated_at": "...",
  "state": "answered | abstain | error",
  "answer": "Yes. The report says X [1]; later Y [2].",
  "verdict": "yes",
  "path": [{"from": "entity", "relation": "ACQUIRED", "date": "2023-10-07", "to": "entity", "sources": [1]}],
  "sources": [{"n": 1, "title": "...", "outlet": "...", "url": "...", "published_at": "...", "passage": "..."}],
  "citation_check": {"passed": true, "problems": []},
  "changed_since_as_of": {"changed": true, "later_answer": "..."},
  "abstain": {"missing": ["..."], "related": [{"title": "...", "url": "..."}]},
  "cost": {"calls": 1, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0, "spent_usd": 0.0, "list_price_usd": 0.0, "model": "..."}
}
```

### 6.3 Time travel (as-of)

Verified signatures and the 10-line examples are in [selfgraph-notes.md](selfgraph-notes.md).

- Slider range = workspace min and max `published_at` (built-in: Sep 26 2023 to Dec 25 2023, counted from `corpus.json`). Default = max (everything).
- Moving it calls `ask` with `as_of` = slider date. No source with `published_at` after that date may appear in path, answer or sources (tested).
- After the as-of answer, the API also computes the "latest" verdict (cached) and sets `changed_since_as_of` when verdicts differ.
- No relevant article before the date → abstain, not an empty card.
- Interpretation to confirm: article publish date = fact event time. MultiHop-RAG temporal questions compare report dates, so the slider is a product feature and the eval's temporal slice is the proof.

### 6.4 Watch, refresh, diff

- **Save**: `POST /watches` stores question and workspace. The first check runs immediately and stores the baseline `watch_check`.
- **Refresh**: `POST /workspaces/{id}/refresh`. Step 1 returns an estimate: at most one call per active watch; a watch whose retrieval context hash is unchanged since its last check is a cache hit (0 calls). If nothing was ingested since the last check: "nothing new since <time>", 0 calls.
- Per watch: re-ask with `known_at = now`. Compare normalised verdicts only. Wording differences do not count. abstain → answered and answered → abstain count.
- **Changed** = verdict differs from the last stored check. The check stores `new_source_ids` = evidence article ids in the new answer that were ingested after the previous check and are absent from the previous evidence.
- **Old answer** is reproduced with `known_at = previous_check.checked_at` (an ISO timestamp; verified to show only what was written before it), not by trusting stored text alone. Show both side by side: verdict, answer, citations. If a single-value relation superseded, show the "superseded" note.
- **Quota**: if the daily cap is hit mid-refresh, remaining watches get `status = not_checked_quota` and display "not checked yet", never a stale "no change".
- **Unwatch** keeps history; the brief still lists it.

### 6.5 Abstain

Shown when `check_answerable` says the terms are not grounded, retrieval returns no evidence, or the as-of date predates all relevant articles. The card says "Insufficient information in these sources", what was missing, and the closest articles labelled "related, not answering". Visually distinct from errors (different colour, icon, no red). In eval, the 301 null queries count correct only on abstain.

### 6.6 Brief

`brief/render.py` returns Markdown, downloaded in one click. Sections: title (the question), workspace, as-of date and generation time, answer and verdict, path as an ordered list `entity -[relation, date]-> entity`, numbered citations (title, outlet, URL, published date, supporting quote), citation-check result, model, tokens, "$0.00 (free tier)", and for a watched question the history of checks with old versus new and the causing source. Every `[n]` in the answer matches a citation. Abstain answers export and say so. Print view is a stretch: the same Markdown rendered in a print-styled page, no PDF library.

## 7. LLM client

- **Interface:** `complete(prompt, *, purpose, model=None, max_tokens, temperature=0, json_schema=None) -> Result(text, tokens_in, tokens_out, seconds, cache_hit)`.
- **Cache:** on-disk JSON file per call, key = sha256 of (provider, model, prompt, params). Two roots: `cache/eval/` (committed) and `.cache/llm/` (ignored). Which root is chosen by `purpose`.
- **Token bucket:** per-provider RPM, TPM, RPD from `config/providers.toml`. Honours `Retry-After`. Pre-flight quota probe on startup. 429 counts and wait time are written to `llm_call` (the limits ledger reads them).
- **Provider chain:** extraction and UI may fall back down the chain. **Eval uses one pinned model; fallback is disabled; a rate-limited run waits and resumes, never swaps.**
- **Fairness:** both eval systems use the same pinned model (`gemini-3.1-flash-lite`), prompt template, temperature and max output tokens. Thinking disabled.
- **Ledger:** every call, cached or not, is recorded. Latency numbers use uncached calls only; cached replays are reported separately.

## 8. HTTP API

Local only (`127.0.0.1`). JSON. All errors are `{ "error": {"code", "message"} }`; the UI shows "Something failed, try again" and keeps the question text.

| Method and path | Purpose |
| --- | --- |
| `GET /api/health` | liveness, version, provider and quota summary |
| `GET /api/workspaces` | list with date range, article count, example questions |
| `POST /api/workspaces/{id}/sources` | body `{urls:[...]}` or `{feed_url}` or `{title, date, text}`; returns job ids |
| `GET /api/workspaces/{id}/sources` | per-article rows with status, reason, cost |
| `POST /api/sources/{article_id}/retry` and `PATCH /api/sources/{article_id}` | retry; edit date |
| `GET /api/quota` | calls used today, cap, reset time |
| `POST /api/workspaces/{id}/ask` | `{question, as_of?}` → answer object (6.2) |
| `GET /api/workspaces/{id}/history` | questions asked this session |
| `GET/POST /api/workspaces/{id}/watches`, `DELETE .../{watch_id}` | list, save, unwatch |
| `POST /api/workspaces/{id}/refresh?dry_run=true` | estimate; without `dry_run` runs it |
| `GET /api/watches/{id}/history` | checks and flips |
| `POST /api/brief` | `{ask_id}` or `{watch_id}` → Markdown download |

## 9. UI

Single page, vanilla JS, no build step. The question box is the first thing on screen.

1. **Header:** workspace switcher (always visible), quota meter, version footer.
2. **Ask:** input (empty not submittable), three example questions per workspace (empty "My workspace" shows "Add sources to start"), loading state, question stays visible above the card.
3. **Answer card:** answer with `[n]` markers; path chain left to right (collapse beyond 8, "show all"); sources list (number, title, outlet, date, link, passage); clicking a path hop highlights its source rows; citation-check badge; cost line (seconds, tokens in/out, "$0.00 spent (free tier); list-price equivalent $X"); Watch and Export brief buttons.
4. **As-of slider** under the card.
5. **Abstain card:** distinct style, what is missing, related articles.
6. **Add sources panel:** textarea for URLs (feed URL if built), per-URL status rows with Retry and Paste text instead, batch summary with cost chips, notice "article text is sent to the LLM provider; public articles only".
7. **Watchlist:** each item shows latest short verdict, last checked time, number of sources, state (changed, no change, not checked yet); Refresh button with the estimate; changed items open the old-vs-new view with the causing sources.
8. **History:** questions asked this session; clicking re-shows the stored card.

Design rules: abstain, error and failed-citation states are three different looks. Animations at most once per state change.

## 10. Eval

Runs on the built-in workspace only. User workspaces and watches never enter it.

- **Data:** MultiHop-RAG (`corpus.json` 609 articles, 2,556 queries; types comparison, inference, temporal, null; 301 null). **No official train/test split**: it is an eval-only set. We use a seeded stratified sample of 200 (500 requests a day on the pinned model, D-047) for fast reruns and report the full set if the quota clock allows.
- **Sample:** `eval/sample.py` takes a seed and writes `data/sample_ids.json` (committed). A separate seeded 30-query dev draw is the only data used for tuning. No tuning on the 200 after the first full run.
- **Systems:** graph (this product's pipeline) and vector RAG baseline. Baseline = same article text, same chunk size, same top-k, same answer model and prompt; embeddings are bge-small via fastembed. Only retrieval differs. Settings are printed at the top of the output.
- **Scoring:** exact-match style accuracy per MultiHop-RAG's answer formats overall and per type; null queries correct only on abstain.
- **Outputs:** one table to stdout and to `data/results/summary.{csv,md}`; per-question file `data/results/questions.csv` (id, type, gold, answer, correct, tokens, seconds, system); settings file. Cost: tokens per question both systems, actual spend $0, list-price equivalent per 1,000 questions; extraction and indexing tokens reported separately. Latency p50 and p95 on uncached calls.
- **Commands:** `make eval` (200 sample, cache replay), `make eval-full` (2,556), `make eval-fresh` (bypass cache, needs live quota).
- **Claim rule:** "beats vector RAG" only if graph wins overall on the full set. Per-type losses stay in the table.

## 11. Limits ledger

`docs/limits.md`: each limitation, the measurement that exposed it, the fix (linked commit) and the before/after number. Minimum entries: free-tier rate limits (429 counts, wait time), extraction precision on 30 hand-checked relations, latency p50 and p95, LLM calls per article, URL fetch success on about 20 real URLs, flip reproducibility on 5 watched questions. Starting rows come from the PRD "Limits we already know" table.

## 12. Failure behaviour

| Case | Behaviour |
| --- | --- |
| URL unreachable, blocked, paywalled, not HTML, too short | Row failed with plain reason, Retry and Paste text instead; others continue |
| Feed with zero usable entries; redirect to homepage; non-English page; 5 MB page | Each ends in a clear status row, never a crash or hung spinner |
| Daily cap reached | New URLs queue as "quota reached, resumes after reset" |
| Provider 429 | Token bucket waits using `Retry-After`; counted in ledger; eval never swaps model |
| Extraction returns bad JSON | One repair retry; then row failed `llm_error` |
| Citation check fails twice | Answer shown with "citation check failed" and sentences listed |
| Question terms not in graph | Abstain card |
| Server error on ask | "Something failed, try again", question text kept |
| Refresh with no new articles | "nothing new since <time>", 0 calls |
| Refresh hits cap | Remaining watches "not checked yet" |
| HydraDB unreachable | API health shows degraded; UI shows a banner; dev uses SQLite store |

## 13. Testing strategy

- **Unit** (`pytest`, no network): LLM cache keying, token bucket timing with a fake clock, date selection order, failure-reason mapping, verdict normalisation and diff, path collapse, brief rendering (`[n]` ↔ citations), sample determinism.
- **Integration** (no network): ingest and ask against SelfGraph `SQLiteStore` with a scripted fake LLM and fixture HTML. Covers: add three URLs → ask → watch → add newer fixture → refresh → flip with causing source → brief.
- **Live checks** (manual, need the box and keys): HydraDB round trip, 20-URL fetch success, extraction spot-check, eval runs.
- CI runs unit and integration with the fake LLM only. It never calls a real provider.

## 14. CI/CD and workflow

- **`ci.yml`**: `lint` (ruff check and format check), `test` (pytest), `docs-gate` (PR that changes `src/throughline/prompts/`, `config/` or `data/sample_ids.json` must also change `docs/DECISIONS.md` or `CHANGELOG.md`), `commit-hygiene` (conventional commit subjects; no co-author trailers).
- **No deploy workflow on day one.** The static replay site (issue in M5) adds `deploy.yml` for Cloudflare Pages if time allows; it needs `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` from Harsh.
- **Branch and commit rules** are in [AGENTS.md](../AGENTS.md): one issue per branch, one PR per issue, Conventional Commits, squash merge, no AI attribution lines.

## 15. Definition of done (maps to the PRD "Done bar")

Every acceptance box in REQUIREMENTS.md passes by eye (stretch excepted); `make eval` runs end to end from the committed cache; the demo flow runs live against the real HydraDB node (not SQLite) in under 3 minutes; a stranger can add three URLs, ask, watch and export without help.

## 16. Open questions

Blocking, first hour (tracked in issues #2, #3, #25): free Gemini key and AI Studio limits; OK to install Docker on the box; which three or four real article URLs plus one newer "flip" article for the demo; repo is set.

Can wait: submission format and fields (Discord, issue #38); Cloudflare account for the replay site; go-to-market stays a hypothesis with no price; whether fetching the chosen public sites is acceptable (respect robots and terms); SelfGraph PR for HydraDBStore bugs needs an approved upstream issue first.
