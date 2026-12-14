# Throughline — Product Requirements (v3: product, $0 stack)

Hackathon: Prove It, the HydraDB Hackathon (https://luma.com/hlswhrnt). Deadline **Dec 15, 2026, 9:00 AM IST**. Built by Harsh (@devloperhs).
Inputs: [research.md](research.md), [scope.md](scope.md), [free-stack.md](free-stack.md). Facts are cited; anything unconfirmed is tagged **(unverified)** or sits in Open Questions.

**History.** v1: [prd-v1.md](prd-v1.md). v2: $0 stack, build → limits → fix → bench: [prd-v2.md](prd-v2.md). **v3 (Dec 14, ~3:45 PM IST):** v2 was a benchmark with a UI on one fixed corpus. Harsh approved turning it into a product: bring your own sources, watched questions, evidence brief. The benchmark is now the proof that runs on the built-in workspace, not the product. Conflict badge moved to stretch.

## Problem Statement
Analysts who track news (comms and PR, OSINT, competitive intel, risk) keep a standing list of questions: "is X still the case?", "who is linked to whom?", "did anything change since last week?". Today they re-search and re-read by hand, can't show which report said what and when, and don't notice when a new article quietly changes an old answer. Keyword or vector search returns passages that look relevant but not how documents connect, which report is newer, or whether the sources say anything at all. Throughline lets an analyst point it at their own sources (URLs or an RSS feed), ask questions answered from a versioned graph with the path and numbered citations, **watch** the questions that matter so a new article that changes an answer is flagged with old vs new and the source that caused it, and export a dated evidence brief. The organizer's framing: RAG "can't tell you how documents connect, or which fact stopped being true last month" (announce post https://x.com/i/status/2131640619781312905).

## Users and why they'd pay
| User | Standing question | Why they'd pay |
|---|---|---|
| PR / comms lead | "What has been reported about us or a competitor, and did anything change since the last report?" | Watched questions replace daily re-checking; the brief goes straight into an exec update |
| OSINT / investigative researcher | "Who is linked to whom across these reports?" | Path view makes links checkable; abstain avoids false links |
| Competitive-intel analyst | "Did A's announcement change after B's report?" | "Answer changed" alerts with the causing source replace manual cross-reading |
| Risk / compliance analyst | "What did we know about X on date D?" | As-of view and a dated brief give a defensible record of knowledge |
**Why it recurs:** a watched question is a standing job that never finishes; every new article is a reason to come back and re-check. That recurring value is the hypothesis for a monthly per-seat subscription (comparable products are **(unverified)**; no customer interviews; no price is claimed). **Wedge: trust.** Every answer is checkable (path + numbered sources + citation check), refuses to guess, and costs the user nothing per added article on a free LLM tier (about one LLM call per article, counted and shown).

## Constraints: $0 stack
Hard rule: no card charged, nothing paid. Anything that needs a card or a payment method is a **fallback only with Harsh's explicit ok**, not part of the plan. Status tags: [docs] = official docs fetched Dec 14 2026; [3rd] = third-party page, read by us, not official; [unverified] = could not confirm, Harsh must check. Full tables and quotes in [free-stack.md](free-stack.md).

| Piece | Primary (free) | Why / limits | Fallbacks (in order) |
|---|---|---|---|
| **LLM: extraction + answers** | **Gemma 4 via Gemini API free tier** | [3rd] 30 RPM, 14,400 RPD (TPM not published). Google no longer prints limits in docs; they show only in AI Studio, so **Harsh must read his project's numbers first** ([docs](https://ai.google.dev/gemini-api/docs/rate-limits), [3rd](https://imisofts.com/blog/gemini-api-free-tier-limits/)). Free tier content may be used to improve Google products [docs](https://ai.google.dev/gemini-api/docs/pricing); fine for a public news corpus | 1) Gemini 3.5 Flash-Lite free: [3rd] 15 RPM, 250K TPM, 500 RPD. 2) **Cloudflare Workers AI**: [docs] 10,000 Neurons/day free, resets 00:00 UTC; llama-3.1-8b-instruct-fp8-fast = 4,119 neurons/M in, 34,868/M out ([pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/)). 3) OpenRouter `:free`: [docs] 20 RPM, 50 RPD under $10 credits ([limits](https://openrouter.ai/docs/api-reference/limits)). 4) Local CPU model on the box (stretch, unmeasured) |
| **Not usable** | - | Gemini 3.8 Flash free: [3rd] only 5 RPM / 20 RPD. Groq: [docs] table of "base limits" (plan label ambiguous): gpt-oss-120b 30 RPM, 1K RPD, **8K TPM, 200K TPD** ([limits](https://console.groq.com/docs/rate-limits)). Mistral free plan: [docs] no API use, calls fail with 402 ([docs](https://docs.mistral.ai/deployment/laplateforme/tier/)). GitHub Models: [docs] **retired Jul 30 2026** ([docs](https://docs.github.com/en/github-models/prototyping-with-ai-models)). Cerebras: [docs] "$5 Free Trial credits", not a standing free tier; card requirement [unverified] ([limits](https://inference-docs.cerebras.ai/support/rate-limits)). NVIDIA NIM: [3rd] ~40 RPM free, no increases ([forum](https://forums.developer.nvidia.com/t/api-rate-limit-increase-is-not-granted-by-requesting-it-here/368420)); not checked further | - |
| **Embeddings (RAG baseline only)** | **bge-small-en-v1.5 on the box CPU** via fastembed | Measured here: 500 chunks (1,200 chars) in 21.9 s; all 5,546 chunks ≈ 4 min on 8 vCPU. $0, no quota, deterministic | Gemini Embedding 2 free: [3rd] 1,000 RPD |
| **Graph retrieval** | SelfGraph BM25 seeds + BFS (no embeddings) | Default tier is free and deterministic [docs](https://github.com/hydra-db/selfgraph#levels) | - |
| **HydraDB compute** | **This box** (bot box): 8 vCPU Intel Xeon with AVX-512/AMX, 15 GiB RAM (13 free), 116 GB free disk, x86_64, Debian 13, sudo works. **Docker is not installed** (checked, not installed). ghcr.io and Docker Hub answer (401 auth challenge) | Install Docker via sudo (free, needs Harsh's ok) and run `ghcr.io/hydra-db/hydradb:0.5.0` [docs](https://github.com/hydra-db/hydradb#run-with-docker); or build from source (cargo/rustc/gcc exist; GraphBLAS + Rust 1.99 needed, [issue #399](https://github.com/hydra-db/hydradb/issues/399)). Keep the store on /workspace so it persists | 1) **GitHub Codespaces**: [docs] free personal quota 120 compute hrs + 15 GB-month/mo; with no payment method, use is blocked at quota (so can't overspend) ([docs](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces)); core-hours scale with machine size. 2) Oracle Cloud Always Free: [docs] Always Free includes Arm Ampere A1 and AMD compute, "out of host capacity" errors documented; card at signup [unverified] ([docs](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)). 3) GCP e2-micro: [docs] 1 free VM, 30 GB disk ([docs](https://cloud.google.com/free/docs/free-cloud-features)); RAM/card [unverified], likely too small. **Ruled out:** HF Spaces Docker ([docs] Gradio/Docker Spaces need a paid plan; only static Spaces are free: [docs](https://huggingface.co/docs/hub/spaces-overview)); Fly.io (pricing page shows pay-as-you-go only); Railway Free ([docs] 1 vCPU/0.5 GB per service, sleeps; too small, unverified) ; Render free (web services only: [docs](https://render.com/docs/free)) |
| **Demo hosting** | **Static replay site** on Cloudflare Pages: [docs] free plan 500 builds/month ([docs](https://developers.cloudflare.com/pages/platform/limits/)) | The corpus is fixed, so precompute and cache the example questions, the 500-sample answers, and as-of variants as JSON; the static UI replays them. **Live mode** (real HydraDB + LLM) runs on the box/laptop for the video. No always-on server needed | Cloudflare quick tunnel to the box for a live URL [unverified]; Vercel/Netlify free static [unverified here] |

### Free-LLM workload budget (computed from the corpus on disk)
Corpus: 609 articles, 6,297,171 chars = **1.41M tokens (words×1.33) to 1.57M (chars/4)**; mean 2.3-2.6K tokens, max ≈ 17.8K. Query mean 299 chars ≈ 75 tokens.
- **Default SelfGraph LLM extraction does not fit any free tier.** It runs 4 passes per chunk (entities, relations, preferences, decisions) [docs](https://github.com/hydra-db/selfgraph/blob/main/docs/inserting.md#with-an-llm). Chunk counts (measured with `chunk_text`): 3,735 chunks at 512 tokens (default) = **14,940 calls**; 1,900 at 1,024 = 7,600; 1,021 at 2,048 = 4,084; 696 at 4,096 = 2,784.
- **Chosen: one extraction call per article** (609 calls, JSON entities + typed relations + event dates), inserted as facts. Tokens: 1.41-1.57M input + prompt overhead (assume 0.25M) + output (assume 0.2-0.4M). On Gemma 4 at 30 RPM: 609 / 30 = **≈ 20 min** if its TPM allows ~90K input TPM (TPM [unverified]); 4% of the 14,400 RPD. On Flash-Lite (500 RPD) it needs 2 days, or pack 3 articles per call (≈ 203 calls).
- **Answers**: dry run 50 q × 2 systems = 100 calls; eval 500 × 2 = 1,000 calls; ≈ 2K input tokens (assumed: ~5 chunks or the graph context budget) + ≤ 60 output tokens (thinking disabled). Total **1,100 calls ≈ 37 min at 30 RPM** on Gemma 4. Full 2,556 × 2 = 5,112 calls ≈ 2.8 h at 30 RPM; whole project ≈ 7-8K calls, inside 14,400 RPD if the numbers hold.
- **Cloudflare fallback math** (llama-3.1-8b-fp8-fast): extraction ≈ 6.8K neurons in + 6.3-12.9K out = **13-20K neurons = 1.3-2 days of allocation**; 1,100 answers ≈ 11.4K neurons ≈ 1.1 days. Two allocations reset before the deadline (00:00 UTC = 5:30 AM IST), so it covers extraction-or-answers, not both. Treat as emergency only.
- **Quota clocks (IST):** Gemini RPD resets midnight Pacific = **1:30 PM IST**, so only one day's RPD is usable before the deadline. Cloudflare resets 5:30 AM IST.
- Assumptions marked "assume" are mine, to be replaced by measured values in the Limits step.

### Levers (the "fix" step)
1. **Cache every LLM call on disk** (key = model+prompt+params); commit the cache. `make eval` replays free. 2. **Hybrid extraction**: spaCy entity candidates (free, fast) + one LLM call per article for relations/dates. 3. **Token-bucket client** honoring `Retry-After`, with RPM/TPM/RPD config per provider and a pre-flight quota probe. 4. **Provider fallback chain** for extraction/UI only; frozen pinned model for eval. 5. **Pack short articles** into one call if RPD is the binding limit. 6. **Same answer model for both systems** (fairness). 7. Disable thinking, cap output tokens, short answers.

### Per-article cost for user-added sources
- Fetch + readability-style extraction: no LLM, no cost. Candidate free libraries (verified on PyPI Dec 14 2026): trafilatura 2.4.0 (Apache-2.0, extraction and metadata incl. dates) https://pypi.org/project/trafilatura/ ; feedparser 6.0.14 (BSD-2, RSS/Atom) https://pypi.org/project/feedparser/ ; readability-lxml 0.9 (fallback) https://pypi.org/project/readability-lxml/.
- spaCy entity candidates: about 0.3 s per article (measured: 60 articles in 19.0 s, `probe/p2.py`).
- LLM: **one call per article** (about 2.3-2.6K input tokens on average for news, computed from the 609-article corpus, plus prompt overhead). The stock SelfGraph LLM pipeline would make 4 calls per 512-token chunk: on this corpus 3,735 chunks, i.e. about **24.5 calls per article on average** (14,940 / 609, computed). The UI shows the actual numbers per added article.
- 100 added articles ≈ 100 calls ≈ 0.7% of a 14,400 RPD day and ≈ 3.5 min at 30 RPM (limits are [3rd], see above). Protecting the eval quota: user ingestion has a daily cap (config, default 150 calls, my choice) and the benchmark workspace's cache is committed, so eval never re-spends it.

## User Stories

### Epic: Workspaces and bring-your-own sources
- As an analyst, I want to paste article URLs or an RSS feed into a workspace so that I can ask questions about the sources I follow, not a fixed corpus.
  - [ ] Two workspaces at launch: **"MultiHop-RAG news (built-in)"**, read-only, 609 articles (Sep 26 to Dec 25 2023), the one the benchmark runs on; and **"My workspace"**, empty and writable. A workspace switcher is always visible; each workspace has its own graph namespace so user data never touches benchmark data.
  - [ ] "Add sources" accepts (a) one or more URLs, one per line, and (b) an RSS/Atom feed URL (adds up to the 25 newest entries, my default cap).
  - [ ] Each URL shows its own status row: queued → fetching → extracting → analysing (1 LLM call) → added, or failed with a plain reason (unreachable, timed out, blocked/paywalled, not HTML, text too short, duplicate URL or content). One failure never stops the others; failed rows have **Retry** and **Paste text instead** (title, date, text).
  - [ ] Each added article gets a **source id** (its URL) and a **published date** (from the page metadata, else the RSS entry, else the user's entry; if none is found it is marked "date unknown, using today" and editable). Published date is the fact's event time; ingestion time is when the graph learned it (SelfGraph `event_time` and known time, https://github.com/hydra-db/selfgraph/blob/main/docs/concepts.md).
  - [ ] Every added article goes through the **same hybrid pipeline** as the built-in corpus: spaCy entity candidates + one cached LLM call for typed relations and dates, written to HydraDB via SelfGraph. Re-adding the same URL is a no-op (cache hit, 0 calls).
  - [ ] Each row, and a batch summary, shows the **free-tier cost**: LLM calls (1), tokens in/out, seconds, "$0.00", and "stock pipeline would need N calls" (chunks × 4, computed per article).
  - [ ] A quota meter shows today's calls used vs the configured daily cap; when it is reached, new URLs queue with "quota reached, resumes after reset" instead of failing.
  - [ ] Fetch is simple on purpose: plain HTTP GET with a timeout, no JavaScript rendering, no paywall bypass, no login. Pages that need either fail gracefully with "Paste text instead".
  - [ ] Edge: a feed with zero usable entries, a URL that redirects to a homepage, a non-English page, and a 5 MB page each end in a clear status row, not a crash or a hung spinner.

### Epic: Watched questions
- As a comms or intel analyst, I want to save a question and be told when new articles change its answer so that I don't have to re-ask it.
  - [ ] An answer card has **Watch this question**. Saved questions appear in a Watchlist for that workspace, each with its latest short answer ("verdict": Yes/No, entity, or "insufficient information"), the date it was last checked, and the number of sources behind it. The watchlist survives an app restart.
  - [ ] A **Refresh** button re-answers every watched question against the current graph (manual trigger; no background scheduler). Before running, it shows the estimated LLM calls (at most one per watched question; unchanged retrieval context is a cache hit, 0 calls).
  - [ ] **Answer changed** is flagged when the verdict differs from the last stored one (wording-only differences in the explanation do not count; abstain → answered and answered → abstain do count). Unchanged shows "checked, no change" with the time.
  - [ ] A changed question shows **old vs new** side by side (verdict, short answer, citations), and **the new source(s) that caused it**: new articles (ingested since the last check) that appear in the new answer's numbered evidence and not in the old one's, each with title, outlet, URL, published date.
  - [ ] Old answers are reproduced as the graph knew them then, using the known-at read (`known_at` = last check time; https://github.com/hydra-db/selfgraph/blob/main/docs/concepts.md#time-and-changing-facts), not by trusting stored text alone. When a schema relation type has a single-value limit (e.g. one current holder of a role), the newer fact supersedes the older one and the card says "superseded" (https://github.com/hydra-db/selfgraph/blob/main/docs/schema.md#contradictions); the flip does not depend on supersede and works from the answer diff alone.
  - [ ] A watched question can be unwatched; its history (checks and flips) stays visible in the brief.
  - [ ] Edge: refreshing with no new articles reports "nothing new since <time>" with 0 calls; a refresh that hits quota marks the remaining questions "not checked yet" instead of showing stale "no change".

### Epic: Evidence brief export
- As an analyst, I want to export an answer as a brief so that I can hand it to my boss or file it.
  - [ ] An **Export brief** button on any answer card (and on a flipped watched question) downloads a Markdown file in one click.
  - [ ] The brief contains: title with the question; the workspace name; **as-of date** (slider position, or "latest") and generation time; the answer and verdict; the **graph path** as an ordered list (entity -[relation, date]-> entity); **numbered citations** with title, outlet, URL, published date and the supporting quote; the citation-check result; the model name, tokens used and "$0.00 (free tier)"; and, for a watched question, the history of checks with old vs new answers and the source that changed it.
  - [ ] Every `[n]` in the answer text matches a numbered citation in the brief. Abstain answers export too and say so.
  - [ ] PDF is a stretch: a print-friendly view of the same brief (browser "Save as PDF"); no PDF library.

### Epic: Ask a question
- As an analyst, I want to type a natural-language question about the selected workspace so that I get an answer without writing queries.
  - [ ] A single input box is the first thing on screen, with 3 clickable example questions for the selected workspace (built-in: taken from MultiHop-RAG's own query types; example format at https://huggingface.co/datasets/yixuantt/MultiHopRAG). An empty "My workspace" shows "Add sources to start" instead.
  - [ ] Submitting shows a loading state, then the answer card. The question stays visible above the card.
  - [ ] Empty input is not submittable. A question that errors server-side shows "Something failed, try again" and keeps the question text.
  - [ ] Questions asked in a session stay in a history list; clicking one re-shows its card without re-running it.

### Epic: Answer card (path and sources)
- As an analyst, I want every answer to show how the system got there so that I can verify it before I use it.
  - [ ] The card has: the answer (short, 1-3 sentences; Yes/No or entity name where the question is a Yes/No or entity question), a **path** (chain of entities and relations from the question's seed entities to the answer, each hop labeled with its relation and date), and a **sources** list.
  - [ ] Every factual sentence in the answer carries a bracketed number `[n]` that matches a row in the sources list (SelfGraph `numbered=True` evidence, https://github.com/hydra-db/selfgraph/blob/main/docs/retrieval.md#citing-the-context).
  - [ ] Each source row shows: number, article title, outlet, published date, link/URL, and the supporting passage text. Clicking a path hop highlights the source rows that support it.
  - [ ] The citation check (SelfGraph `check_citations`, LLM-free) runs on every answer. If it reports uncited, unknown or unsupported sentences, the system retries once; if it still fails, the card shows the answer with a visible "citation check failed" badge listing which sentences, never silently passing.
  - [ ] Path is drawn left to right as a short chain; if more than 8 hops/nodes, it collapses to the top 8 with a "show all" toggle (no hairball).
  - [ ] Each card shows its own latency (seconds), tokens in/out, and "$0.00 spent (free tier); list-price equivalent $X", the same numbers `make eval` reports. Cost-per-question is a selling point: marginal cost is $0 and every token is counted.

### Epic: Time-travel (as-of date)
- As a risk analyst, I want to re-ask the same question "as of" an earlier date so that I see only what was reported by then.
  - [ ] A date slider spans the selected workspace's published-date range (built-in: **Sep 26 2023 to Dec 25 2023**, min/max published_at counted from `corpus.json`; user workspaces: min/max of their articles), defaulting to the latest date (= everything).
  - [ ] Moving the slider re-runs the current question with SelfGraph `as_of` set to that date. The card updates: path, answer and sources contain no article published after the date.
  - [ ] When the answer differs between the slider position and "latest", the card shows a small "answer changed since this date" note with the later answer.
  - [ ] Moving the slider to a date earlier than any relevant article gives the abstain state (below), not an empty card.
  - [ ] Interpretation to confirm: article publish date = fact event time. Known limitation: MultiHop-RAG's temporal questions compare report dates ("after the TechCrunch report on October 7 ... and the article on October 30, was there a change?"), so the slider is a product feature first and the eval's temporal slice is the proof of date handling.

### Epic: Not in the sources
- As an analyst, I want an explicit "not in the sources" answer so that the tool never invents a link.
  - [ ] When SelfGraph's `check_answerable` reports the question's terms are not grounded, or retrieval returns no supporting evidence, the card shows "Insufficient information in these sources" (matches MultiHop-RAG's own null answer wording, "Insufficient information.") plus what was missing and the closest articles found, labeled as "related, not answering".
  - [ ] The abstain state also appears in the eval's null slice: 301 null queries in the dataset count correct only when the system abstains.
  - [ ] The abstain state is visually distinct from errors.

### Epic: Eval as a product feature
- As a judge or skeptical analyst, I want to rerun the numbers myself so that I can trust the claim that the graph beats vector RAG.
  - [ ] The benchmark runs **only on the built-in MultiHop-RAG workspace** (read-only, own namespace); user workspaces and watched questions never enter it.
  - [ ] `make eval` from a clean checkout reruns every number in the README: accuracy overall and per query type, cost per question, latency per question, for graph and baseline. It prints one table and writes it to a file (CSV and Markdown).
  - [ ] A separate `make eval-full` runs all 2,556 queries; `make eval` runs the seeded stratified sample (see below). Same seed gives the same sample IDs, committed to the repo as a file.
  - [ ] The baseline is a vector RAG over the **same article text**, same chunk size, same top-k setting, same answering LLM and prompt as the graph path; only retrieval differs. Settings are printed at the top of the output.
  - [ ] Cost: every LLM call's tokens are logged. Report per question: tokens in/out, actual spend ($0 on free tiers), and a **list-price equivalent** computed from the model's published paid price (read from config and printed; source link in README). Indexing/extraction tokens reported separately. Latency = wall time per question, p50 and p95, **measured on uncached calls** (cached replays are reported separately and never used for latency).
  - [ ] **Every LLM call is cached on disk** keyed by (model, prompt, params). A rerun of `make eval` from the committed cache reproduces accuracy and token counts for free, in minutes. `make eval-fresh` bypasses the cache (needs live quota).
  - [ ] Both systems use the **same pinned answer model, same prompt template, same temperature, same max output tokens**. Provider fallback is disabled during eval; if the pinned model is rate-limited the run waits and resumes, never swaps models.
  - [ ] A per-question results file (question id, type, gold, answer, correct, tokens, seconds, for both systems) is committed, so any number is traceable.
  - [ ] The write-up states plainly: **MultiHop-RAG has no official train/test split**; it is an eval-only set (HF lists one "train" split; verified at https://datasets-server.huggingface.co/splits?dataset=yixuantt/MultiHopRAG). We use a seeded stratified sample for fast reruns and report the full set too. No tuning on the sample after the first full run (see Process rules).

### Epic: Limits ledger (organizer's lifecycle)
- As a judge, I want to see what limits the builder hit and how each was fixed so that I can tell engineering from luck.
  - [ ] `docs/limits.md` (also a README section and a slide in the demo) lists each limitation found, with the measurement that exposed it, the fix, and the before/after number.
  - [ ] Minimum entries: free-tier rate limits (429 counts, wait time), extraction quality of the cheap model/spaCy (spot-check precision on 30 hand-checked relations), latency p50/p95, LLM calls per article.
  - [ ] Each fix is a commit; the ledger links the commit.

## What We're Building
Ordered by priority (this is also the build order and the cut order from the bottom, see Plan):
1. **Built-in workspace ingestion**: 609 MultiHop-RAG articles (https://huggingface.co/datasets/yixuantt/MultiHopRAG, `corpus.json`) into HydraDB through SelfGraph, source id = URL, event time = published date; hybrid extraction (spaCy + one LLM call per article); batches under 1,000 relations (SelfGraph #1476); all LLM calls disk-cached; re-runnable.
2. **Ask + answer card + path + numbered sources + citation check + abstain** (epics Ask a question, Answer card, Not in the sources).
3. **Bring-your-own sources** (epic Workspaces): paste URLs; per-URL status; cost per article; quota meter; paste-text fallback.
4. **Watched questions** (epic Watched questions): save, manual refresh, answer-changed flag, old vs new, causing source.
5. **Evidence brief export** (Markdown).
6. **As-of slider.**
7. **Eval harness**: `make eval` (seeded stratified 500) and `make eval-full`, vector RAG baseline, per-type table, cost and latency, cache replay.
8. **Limits ledger** (`docs/limits.md`).
9. **README + write-up + demo script/video + X article draft**; clean-machine run instructions (HydraDB start, env, `make ingest`, `make app`, `make eval`).
10. RSS feed input; PDF/print view; static replay site (each is a named cut, see Plan).
Done bar: every checkbox above passes by eye (except items marked stretch), `make eval` runs end to end, and the demo flow below works live against the real HydraDB node (not SQLite).

## What We'd Add With More Time
- **Conflict badge** (stretch, moved from v2): when SelfGraph marks relations `[conflict]` (https://github.com/hydra-db/selfgraph/blob/main/docs/retrieval.md#conflicting-facts), show both claims side by side with sources. News may rarely yield schema-level conflicts; demo it only on a real one or a labeled seeded example.
- Background scheduler for watched questions, email/Slack alerts.
- Entity merge UI and certified facts for analyst-verified claims.
- A graph-vs-RAG toggle on user workspaces.
- Second benchmark on an official split (TimeQA test: https://github.com/wenhuchen/Time-Sensitive-QA).
- JavaScript-rendered pages, sitemaps, PDFs as sources.
- A SelfGraph PR for the HydraDBStore bugs we hit (needs an approved issue first).

## Non-Goals
- No auth, multi-user, billing, teams or sharing. One local user; workspaces are local.
- No paywall bypass, login scraping, JavaScript rendering or crawling beyond the URLs and feed the user gives.
- No background scheduler (manual Refresh only).
- No custom ontology editor: one small fixed schema.
- No claim of beating RAG on every question type; per-type results are reported as measured (https://arxiv.org/abs/2502.11371).
- No Paper Trail run (https://baliseresearch.com/paper-trail/), no fine-tuning, no paid anything.
- Nothing is submitted, posted or messaged by tooling. Harsh submits.

## Demo flow (under 3 min, leads with the product)
Live against the real HydraDB node. Prior edition capped video at 3 minutes (https://hackhydra.hydradb.com/); confirm this one. Target runtime 2:50.
1. **0:00-0:10 Hook.** "Analysts re-check the same questions every day and miss the article that changes the answer. Throughline watches them."
2. **0:10-0:40 Add a source.** In "My workspace", paste 3 real article URLs (pre-checked) about one ongoing story. Status rows run to "added"; each shows "1 call, N tokens, $0.00 (stock pipeline: M calls)". One pre-seeded bad URL shows a graceful failure row with "Paste text instead".
3. **0:40-1:10 Ask.** Ask a multi-hop question. Show the answer card: path chain, numbered sources, citation check passed. Drag the as-of slider once to show the answer at an earlier date. Click **Watch**.
4. **1:10-1:50 Watch it flip.** Paste one **newer** article URL (pre-chosen so it changes the answer). Click **Refresh**: the watched question flags **Answer changed**, old vs new side by side, and the new source that caused it. (If no real article is found that flips a real question by 7 PM, use a clearly labeled fixture article; never present it as organic.)
5. **1:50-2:15 Brief.** Click **Export brief**; open the Markdown: question, answer, path, numbered citations with URLs and dates, as-of date, history of the flip.
6. **2:15-2:35 Proof (20 s).** The eval table on the built-in workspace: graph vs vector RAG per query type, tokens and latency per question, "$0.00", and the one-line honesty note (no official split; seeded sample + full set).
7. **2:35-2:50 Close.** Who pays (watched questions are recurring work), built for $0, `make eval` reproduces every number.

## Submission deliverables
Format not stated on the Luma page. Previous edition required: public GitHub repo, demo video (3 min or less), submission form (https://hackhydra.hydradb.com/). **Confirm in Discord** (https://discord.com/invite/YPtwenvxY8). Prepare regardless:
- A "Built for $0" section in the README and write-up: stack, free-tier limits hit, fixes, cost-per-question.
- Public repo with README (what, how to run, how to reproduce the eval), `make eval`, results files.
- Demo video (<=3 min). Live URL only if it is $0: static replay site (see Constraints).
- Write-up in the form's fields: problem, what it does, how it uses HydraDB + SelfGraph, benchmark and numbers, who pays.
- Go-to-market paragraph (judging criterion 2): users, the recurring watched-question loop, trust wedge, pricing as a hypothesis.
- X article draft (best article prize $50). Posting is Harsh's call.

## Success metrics
Product (pass/fail by eye): every acceptance box ticked (stretch items excepted); the demo runs live in under 3 min; a stranger can add 3 URLs, ask, watch and export without help.
- **Time to first answer on user sources**: seconds from "Add" to answerable for 3 articles, measured and shown (design target: under the 30 s the demo gives it; my target, not a measured fact).
- **Per-article cost**: calls and tokens per added article, mean over the demo set; reported against the stock pipeline's computed calls per article. Actual spend $0.
- **Fetch success rate** on a fixed list of ~20 real URLs (mixed outlets), reported with reasons for each failure. No target before the first measurement.
- **Flip reliability**: the demo flip reproduces from cache on a clean run; a watched question with no new relevant article reports "no change" (checked on at least 5 watched questions).
Eval (the claims the write-up may make, nothing more; built-in workspace only):
- Graph vs RAG accuracy overall and per type (comparison, inference, temporal, null) on the 500-sample, and on the full 2,556 if the quota clock allows.
- **Cost per question (selling point):** tokens in/out per question, both systems; spend $0.00; list-price equivalent per 1,000 questions from the pinned model's published price; extraction cost reported separately (graph: calls and tokens to build; vector index: 0 LLM calls, local embeddings).
- Latency p50/p95 on uncached calls, both systems.
- Reproducibility: `make eval` from the committed cache reproduces accuracy and token numbers; `make eval-fresh` within LLM noise.
- "Beats vector RAG" is claimed only if graph wins overall on the full set; per-type losses stay in the table. Sample ids and seed fixed before comparing; tuning only on a separate 50-query dev draw.

## Limits we already know (measured or read)
| # | Limitation | Evidence | Planned fix |
|---|---|---|---|
| 1 | SelfGraph's stock LLM extraction = 4 calls/chunk, 3,735 chunks → 14,940 calls | [docs](https://github.com/hydra-db/selfgraph/blob/main/docs/inserting.md#with-an-llm) + chunk count measured on the corpus | one call per article via facts insertion; cache |
| 2 | spaCy-only graph is noisy: on a 60-article probe (SQLite, no LLM) it took 19.0 s (≈ 3.2 min for 609) and produced 836 relations, mostly verb-lemma links with junk endpoints (`organization:amazon NAME organization:eu`, `person:sean-krankel TELL thing:june`), entity type errors ("Pixel 8" typed Law), possessive duplicates ("Alameda Research’s") | local probe, `probe/p1.py`, `probe/p2.py` | spaCy for candidates only; LLM relations; measure precision on 30 hand-checked triples |
| 3 | Free LLM limits are not published in docs and are small for flagship-class models (Gemini 3.8 Flash [3rd]: 5 RPM/20 RPD; Groq [docs]: 8K TPM/200K TPD) | see Constraints | pick Gemma 4 / Flash-Lite after reading AI Studio; token bucket; cache |
| 4 | PyPI `selfgraph` 0.3.0 has no `SQLiteStore` that the README shows; git main (0.3.1.dev0) does | import test on both installs | pin the git commit in `requirements` |
| 5 | No Docker on the box; HF Spaces Docker is paid | checks above | install Docker (Harsh ok), else Codespaces |
| 6 | Added URLs are flaky: JS-only pages, paywalls, bot blocks, bad dates | not yet measured (to be measured on ~20 real URLs in the Limits step) | status rows with reasons, paste-text fallback, editable date |
| 7 | HydraDBStore bugs (#1476, #1478, #1477) | [issues](https://github.com/hydra-db/selfgraph/issues) | batch < 1,000 relations; no empty filters; one namespace |

## Risks and workarounds
| Risk | Evidence | Workaround |
|---|---|---|
| **Scope**: v3 adds three epics to a 17 h budget | hour plan below | strict priority order and explicit cut list (Plan) |
| **URL fetch flakiness** (paywalls, JS-only pages, bot blocks, wrong or missing dates, non-article pages) | no data yet; to be measured | simple fetch + readability extraction, per-URL status and reason, never block the batch, "Paste text instead", editable date, pre-check the demo URLs, cache fetched HTML to disk so demos replay offline |
| **User-added articles eat the free LLM quota needed for eval** | 100 articles ≈ 100 calls vs 14,400 RPD [3rd] | separate namespaces; daily cap on user ingestion (default 150 calls); run the eval and commit its cache **before** inviting demo-time ingestion; quota meter in the UI; queue on cap |
| **Watched-question flip is flaky** (wording noise, answer depends on retrieval, supersede needs a schema fit) | design | flip = verdict change only; temperature 0; cached prompts; old answer re-read via `known_at`; pick the demo flip in advance and verify it reproduces; labeled fixture if no real flip exists |
| Demo needs a real newer article that changes a real answer | none found yet | search for it in Phase 1 (by 7 PM); fixture fallback, labeled |
| Extraction quality of the cheap model too low (and now also on messy web text) | spaCy probe noisy; LLM unmeasured | measure on 30 hand-checked triples; if bad, switch extraction to the larger free model, packed |
| **Free-tier numbers wrong or changed** (Gemma 4 limits and model id are [3rd]; Google no longer publishes them) | [3rd](https://imisofts.com/blog/gemini-api-free-tier-limits/), [docs](https://ai.google.dev/gemini-api/docs/rate-limits) | Harsh pastes his AI Studio numbers in hour 1; config + pre-flight probe |
| Graph path doesn't beat RAG on Yes/No comparisons | [arXiv](https://arxiv.org/abs/2502.11371) | report per type; the product stands on watched questions, brief and path even if one slice loses |
| HydraDB can't run for $0 | no Docker on the box; HF Docker Spaces paid | Docker via sudo (free, needs Harsh's ok); Codespaces fallback; dev on SQLiteStore only |
| HydraDB/SelfGraph bugs; larger user namespaces slower | #1476 (batch > 1,024 relations), #1478 (empty filter), #1477 (full-namespace scan), [#399](https://github.com/hydra-db/hydradb/issues/399), [#440](https://github.com/hydra-db/hydradb/issues/440), [#438](https://github.com/hydra-db/hydradb/issues/438) | batch < 1,000 relations; no empty filters; one namespace per workspace; no deletes (rebuild a workspace by dropping and re-adding from cache) |
| Free-tier data used for training | [docs](https://ai.google.dev/gemini-api/docs/pricing) | tell users on the add-sources screen: article text is sent to the LLM provider; public articles only |
| Box may be replaced by an update | system note | everything under /workspace outside dist/build/out/.cache; commit caches and results |
| No official split for MultiHop-RAG | [HF](https://huggingface.co/datasets/yixuantt/MultiHopRAG) | state it; seeded sample; full set |
| No free host for HydraDB (no always-on live URL) | free-stack.md | local live demo in the video; static replay site only if time (cut list) |

## Plan: build → name limits → fix → bench (IST; now ≈ 3:45 PM Dec 14; deadline 9:00 AM Dec 15 ≈ 17 h)
**Phase 1 — Build the product (4:00-11:30 PM)**
- **4:00-5:00 GATE: HydraDB up.** Harsh: Gemini key (free) + AI Studio limits + OK to install Docker. Dev: repo, pin SelfGraph git commit, Docker + HydraDB, one article round-trip, LLM client with disk cache + token bucket, pin the answer model. **If HydraDB is not answering by 5:30 PM**, switch to Codespaces and build on SQLiteStore meanwhile; do not wait.
- 5:00-6:30 Hybrid extractor on 20 articles, eyeball the graph, spot-check triples. Start built-in ingest of 609 in the background (≈ 20 min at 30 RPM if limits hold) and the vector baseline (≈ 4 min). Look for the demo flip article.
- 6:30-8:00 Answer pipeline: answerable → retrieve numbered (`as_of`, `known_at`) → answer with [n] → citation check/retry; answer card with path and sources; abstain.
- 8:00-9:30 Add-sources: URL fetch + extraction + status rows + per-article cost + quota meter + paste-text fallback; second namespace.
- 9:30-11:30 Watched questions (save, refresh, verdict diff, old via `known_at`, causing sources) and Markdown brief. **11:30 PM checkpoint: the full demo flow works once end to end, even if ugly.**
**Phase 2 — Name the limits (11:30 PM-12:30 AM)**
- Run the 50-query dev draw (graph vs RAG). Measure: 429s/waits, calls and tokens per article, extraction precision on 30 triples, latency p50/p95, URL fetch success on ~20 real URLs, flip reproducibility on 5 watched questions. Write `docs/limits.md`.
**Phase 3 — Fix (12:30-4:00 AM)**
- Fix the top three by measured impact (candidates: extraction prompt/model, rate-limit handling, fetch failures, retrieval budget). As-of slider and UI polish here. Re-run from cache; log before/after in the ledger. **4:00 AM feature freeze.**
**Phase 4 — Bench (4:00-7:00 AM)**
- Freeze prompts and sample ids. `make eval` (500 sample, ≈ 1,000 calls ≈ 35 min at 30 RPM), then `make eval-full` in the background; cut at 7:00 AM and report what finished. Verify cache replay on a clean checkout. **Commit the eval cache before any more demo-time ingestion.**
**Close (7:00-9:00 AM)**
- 7:00-8:00 record the ≤ 3 min video on the live app (rehearse once); 8:00-8:30 README "Built for $0", write-up fields, X article draft, confirm format in Discord. **8:30 hard stop; Harsh submits by 9:00.**

### Cut order if behind (cut from the top; each cut has a trigger)
| # | Cut | Trigger |
|---|---|---|
| 1 | `make eval-full` (full 2,556) | quota or time; always best-effort |
| 2 | Static replay site | not done by 7:00 AM |
| 3 | PDF / print view | brief Markdown not done by 11:30 PM |
| 4 | RSS feed input (keep pasted URLs) | add-sources not done by 9:30 PM |
| 5 | As-of slider's "answer changed since this date" note, then slider polish | behind at the 12:30 AM checkpoint |
| 6 | "My workspace" shows only one workspace besides built-in; per-article "stock calls" chip | behind at 12:30 AM |
| 7 | Paste-text fallback and quota meter UI (keep the cap in code) | behind at 12:30 AM |
| **Never cut** | HydraDB-backed ask/answer card with path + sources; watched-question flip; URL add (even one at a time); Markdown brief; `make eval` on the 500 sample with cache; Limits ledger | If even these slip, cut in this order: ledger detail → brief fields → URL status polish; the eval and the flip stay. |
Hard checkpoints: **5:30 PM** HydraDB gate; **8:00 PM** ask works on the built-in workspace; **11:30 PM** whole demo flow once; **4:00 AM** freeze; **7:00 AM** stop eval.

## Open Questions
Block the build (first hour):
1. Repo for Throughline. 2. Gemini API key (free, no card) and the exact **AI Studio rate limits** for Gemma 4 and Flash-Lite (RPM, TPM, RPD). 3. OK to install Docker on the bot box via sudo (free)? Otherwise Codespaces. 4. Which 3-4 real article URLs and one newer "flip" article for the demo (I'll propose candidates from the corpus's stories, Harsh picks).
Can wait: 5. Submission format and fields (Discord). 6. Cloudflare account for a static replay site (free; card not expected, **unverified**). 7. GTM: no price claimed; confirm "monthly per-seat" as a hypothesis only. 8. Is fetching public article URLs from this box acceptable for the demo (respect robots/terms of the chosen sites)? 9. SelfGraph PR for the HydraDBStore bugs ($50 prize) needs an approved issue first ([CONTRIBUTING](https://github.com/hydra-db/selfgraph/blob/main/CONTRIBUTING.md)).
