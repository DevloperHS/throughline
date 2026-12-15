# Limits ledger

Every limit we hit while building Throughline on a $0 stack, how it was measured, what it cost, what we fixed and what we did not. The detailed per-measurement sections follow the ledger table. Numbers carry the date they were taken (2026-12-14 and 2026-12-15) and point at a file or decision.

## Summary

1. The free tier, not the code, set the shape of the system: one extraction call per article (213 real calls for 609 articles against an estimated 13,428 for the stock pipeline) and a pinned answer model with 500 requests a day.
2. The benchmark is partial: 168 of 200 sample questions were completed by both systems because the daily quota ran out. Graph 90 right, vector 80, not significant (McNemar p=0.154). We make no claim over vector RAG.
3. The answer path is slow on HydraDB: the optional answerable check cost 31 to 40 s, retrieval 3 to 7 s, graph wall time p50 11.86 s and p95 35.09 s.
4. Extraction is the weakest part: strict precision 50% and lenient 83% on 30 hand-judged relations (small sample). Fixes (rules v3) apply only to new ingests, so the built-in graph stays as published.
5. Scoring and data limits remain: no official split, both systems abstain about half the time, the vector baseline has no citation retry, and URL fetch worked on 15 of 20 URLs.

## Ledger

PR numbers link to `https://github.com/DevloperHS/throughline/pull/N`. D-numbers are rows in [DECISIONS.md](DECISIONS.md).

| # | Limit | What happened | How measured | Impact | Fixed (PR, decision) | Not fixed, and why |
|---|---|---|---|---|---|---|
| 1 | Gemma 4 31B free tier: 16K tokens a minute | The first pinned answer model could hold about 1.6K tokens of evidence; asks took 70 to 130 s; 0 of 9 answerable live questions were answered | D-019, D-047 (live runs of 12 questions) | Answers abstained because the right chunk rarely fit in the context | Switched answers and eval to `gemini-3.1-flash-lite` (250K TPM): same 12 questions ran with about 4.1K tokens in, 14 s median per ask, 3 answered. [#53](https://github.com/DevloperHS/throughline/pull/53), D-047 | Gemma stays only as a last resort in the product answer chain |
| 2 | Pinned model: 500 requests a day | The shared daily quota ran out near the end of the benchmark; 168 of 200 questions completed by both systems (32 not run) | `data/results/not_run.txt`, [results.md](results.md), D-132 | Partial benchmark; accuracy figures rest on 168 questions; no win claim | Sample cut from 500 to 200 plus a 30-question dev draw (D-047); not-run rows kept visible, never back-filled with another model; report counts them separately ([#61](https://github.com/DevloperHS/throughline/pull/61), D-130, D-132) | The 32 missing questions need a fresh quota day (`make eval` runs only the missing pairs). The quota was shared with live checks of other work; a reservation was not made |
| 3 | HydraDB `check_answerable` scan | On HydraDB it spent 31 of 31 to 33 s in 5 paged `match_edges` calls (a scan of every relation, no cache); on SQLite the same call takes 0.15 s | D-048 (profiled on 12 real questions) | The gate never returned `not_answerable` and cost 31 to 40 s | Gate made optional and off by default; abstain comes from empty evidence or the model's own "Insufficient information." ([#53](https://github.com/DevloperHS/throughline/pull/53), D-048) | The store has no cheaper read. A SQLite copy would serve asks about 5 times faster, but that is an architecture choice left open |
| 4 | HydraDB retrieve latency | `retrieve` costs 3 to 7 s (15 `match_edges` plus 22 `match_nodes` round trips); graph wall time p50 11.86 s, p95 35.09 s against vector 4.11 s and 24.63 s | D-048, [results.md](results.md) | Asks are 3 times slower at the median than the vector baseline | None on our side; one connection is already reused | Needs a change in the store or a SQLite read copy |
| 5 | 512-token chunk holds the exact fact about 60% of the time | At the 6-passage budget the shown passages held 0.60 of the gold supporting sentences and 0.73 of the gold articles | D-049 (24 seeded questions, no LLM) | Many answerable questions abstain: the right article is present but the chunk shown lacks the fact | Budget raised to 6,000 tokens (6 passages, SelfGraph's cap) and prompt context to 4,000 ([#53](https://github.com/DevloperHS/throughline/pull/53), D-049). Adding 1,500 characters per article raised coverage by only 0.00 to 0.05, so it was not built | The chunk size is the real limit, not the model. Full article bodies would reach 0.73 at several thousand more tokens per call |
| 6 | Word-level citation check rejects connectives | The check failed 2 of 3 answered questions on one connective word ("while") | D-049 | Correct answers were rejected or retried | Prompt `answer.v1` edited once to join facts with "and"; after: 2 answered, both passed ([#53](https://github.com/DevloperHS/throughline/pull/53), D-049). A failed check is still never hidden (D-112) | The check stays strict and word-level on purpose; other connectives may still trip it |
| 7 | SelfGraph `TypeError` on rewrite | `'>' not supported between 'datetime.datetime' and 'int'` in `_ops.resettle_endpoints`: 4 articles failed in the full run; in the clean-clone SQLite rebuild 2 of 609 stay unwritten | D-040, [results.md](results.md) (607 of 609 written) | A full cache replay is not a no-op on the graph; SQLite rebuild is 2 articles short | Default is resume, not replay (skips done URLs, 0 writes); retry in the next resume run wrote the 4 (D-040) | Not fixed. SelfGraph is pinned (D-023). Not reported upstream: D-040 says "to report upstream", and the repo has no record that it was filed |
| 8 | Free-tier 503s | 74 "high demand" 503 retries during the 609-article ingest, 0 429s, 213 calls, about 589 s of waiting; model latency mean 6.84 s, p95 12.66 s | `data/results/ingest_builtin_summary.json` | Ingest took 1,400 s wall (4 runs); 1 call error | Ratio-based stop rule and cooldown, resumable ingest ([#50](https://github.com/DevloperHS/throughline/pull/50), D-039) | Provider capacity is not ours to fix |
| 9 | Extraction precision | Strict precision 15/30 = 50% (Wilson 95%: 33% to 67%); lenient 25/30 = 83%; dates ignored 18/30 = 60%. n is 30 | [extraction-spot-check.md](extraction-spot-check.md), section below | Wrong or stale facts can reach an answer | Rules `v3` (CEO_OF wording, former roles, date precision, ANNOUNCED): built-in 1,908 relations to 1,642 offline ([#62](https://github.com/DevloperHS/throughline/pull/62), D-140 to D-145) | Not applied to the built-in graph (frozen to match the benchmark). Precision on v3 and recall were not measured. Prompt fixes not applied (D-146) |
| 10 | v3 rules only for new ingests | The published benchmark uses the v2 graph; user workspaces use v3 | D-140, D-145 | Benchmark numbers describe v2 extraction, not what a new user gets | Replay test pins v2 at 1,908 relations (`tests/unit/test_extract_replay.py`) | A rerun with v3 needs quota that is gone |
| 11 | No official split | MultiHop-RAG has one split and no train or test partition | D-070, [results.md](results.md) | Cannot claim a held-out test | Seeded stratified sample (seed 20261215) and a disjoint 30-question dev draw; tuning only on the dev draw | Cannot be fixed; it is the dataset |
| 12 | Both systems abstain about half the time | Abstain rate 51.8% (graph) and 54.4% (vector); abstain precision 24.1% and 21.7% | [results.md](results.md) | An abstain on an answerable question scores wrong; null slice (100% and 95.2%) looks better than it is | Reported, not hidden | Prompt loosening was tried and reverted (D-046): the abstains come from the evidence |
| 13 | Vector baseline has no citation retry | Graph retries once when the citation check fails; vector does not | D-073, [results.md](results.md) | Small advantage to the graph side | Disclosed in the results | Left in place: the check needs the graph |
| 14 | URL fetch | 15 of 20 URLs (75%) fetched and extracted; 2 blocked (403), 2 http errors (404, 406), 1 unreachable | Section below, D-086 | A quarter of URLs need a retry or pasted text | Per-URL failure reasons, Retry and Paste text ([#54](https://github.com/DevloperHS/throughline/pull/54), [#59](https://github.com/DevloperHS/throughline/pull/59)) | Plain GET only: no JavaScript, no login, robots.txt not consulted. Sample is 20 URLs from 2023 |
| 15 | Wrong dates from pages | Mashable page gave 2026-11-30 for a 2023 article (from a `<time>` tag) | Section below | A wrong date moves a fact on the timeline | Date is editable by the user (D-097) | A page with only a `<time>` tag can still be wrong until corrected |
| 16 | Date is a publication-date proxy | 95% of spot-checked facts carry the article's publication date, not the event date | [extraction-spot-check.md](extraction-spot-check.md) | "As of" answers use when something was reported, not when it happened | v3: month-only and bare-year dates fall back to the article date with `date_source` (D-143) | Event dates inside text are not extracted beyond that |
| 17 | The weak flip | The demo flip adds the saved copy of the TechCrunch timeline article (dataset date 2023-11-18; the live URL is a 404, so it goes in through Paste text) to the base articles. The answer flips No to Yes, and the Yes rests on "agreement in principle ... to return as the company's CEO", a step ahead of the facts, not on an article saying he returned. The 2023-12-18 TechCrunch article did not flip the answer, and the 2023-11-30 Engadget candidate was tried and rejected: it flipped to Yes with a self-contradictory answer ("fired ... OpenAI CEO Sam Altman") | D-129, D-154 | The demo flip is real (3 of 3 runs) but thin, and its source is pasted text | Demo uses base articles plus the saved TechCrunch timeline article, and says so | No article that reports the actual return was in the dataset window we used |
| 18 | Disk full incident | Not documented in the repository (no decision, issue comment or file records it) | none | Unknown | None recorded | Not verified; add the facts here if the owner has them |

## What we would do next

Ranked by expected effect on trust in the answers.

1. Finish the benchmark: run the 32 missing questions on a fresh quota day, then the full 2,556-question set, with the quota reserved for the benchmark alone. Without this there is no claim to make.
2. Re-extract with prompt `extract.v3` and re-measure precision on a fresh hand sample of 30 or more, plus a recall check. Today the fixes are measured only by how many relations change.
3. Cut ask latency: a SQLite read copy of the graph (about 5 times faster in D-048) or a cheaper HydraDB read, so the answerable gate can be turned on.
4. Fix the evidence limit: larger or sentence-aware chunks so the exact fact is in the passage shown (the 60% finding, D-049).
5. Report the SelfGraph `TypeError` upstream with the reproduction from D-040, and drop the 2-article gap.
6. Give the vector baseline the same citation retry, and score free-text yes/no answers more leniently, so the comparison is closer to like for like.
7. Measure fetch success on a fresh list of URLs, and honour robots.txt.

## Measurements

Detail behind the ledger, one section per measurement.


## URL fetch success (M-02)

Measured 2026-12-15 with `python scripts/fetch_check.py --sample 20 --seed 16`: 20 URLs from the 2023 MultiHop-RAG corpus (round-robin across outlets, fixed seed), one plain GET each, no retries, 1 s between requests, no JavaScript, no login. Tracking parameters in the dataset URLs were left as is. No LLM.

- Fetched and extracted: **15 of 20 (75%)**
- Published date found on the page: **15 of 15** successful pages (100%); sources {'page:json_ld': 13, 'page:time_tag': 1, 'page:og_published': 1}
- Reasons: {'ok': 15, 'http_error': 2, 'blocked_or_paywalled': 2, 'unreachable': 1}

| Outlet (dataset) | HTTP | Result | Date | Date source | Chars | Dataset chars |
|---|---|---|---|---|---|---|
| Business World | 200 | ok | 2023-11-05 | page:json_ld | 9959 | 9959 |
| Mashable | 200 | ok | 2026-11-30 | page:time_tag | 4205 | 5813 |
| Polygon | 404 | http_error | - | - | - | 31384 |
| Business Today | 200 | ok | 2023-10-07 | page:json_ld | 3113 | 5949 |
| The New York Times | 403 | blocked_or_paywalled | - | - | - | 6470 |
| Sport Grill | 200 | ok | 2023-11-06 | page:json_ld | 7883 | 7936 |
| The Verge | 200 | ok | 2023-12-07 | page:json_ld | 13367 | 12471 |
| The Roar | 200 | ok | 2023-12-23 | page:json_ld | 4110 | 5271 |
| CBSSports.com | 406 | http_error | - | - | - | 58950 |
| Globes English | 200 | ok | 2023-11-19 | page:og_published | 18442 | 18499 |
| Revyuh Media | - | unreachable | - | - | - | 6447 |
| TechCrunch | 200 | ok | 2023-11-07 | page:json_ld | 5883 | 5883 |
| Insidesport | 200 | ok | 2023-11-04 | page:json_ld | 5103 | 5280 |
| Financial Times | 200 | ok | 2023-10-01 | page:json_ld | 6516 | 6500 |
| The Sydney Morning Herald | 200 | ok | 2023-11-05 | page:json_ld | 7767 | 5814 |
| BBC News | 200 | ok | 2023-10-13 | page:json_ld | 6122 | 6884 |
| Advanced Science News | 200 | ok | 2023-11-01 | page:json_ld | 6005 | 6005 |
| Sporting News | 200 | ok | 2023-12-17 | page:json_ld | 10238 | 10753 |
| Seeking Alpha | 403 | blocked_or_paywalled | - | - | - | 9844 |
| Science News For Students | 200 | ok | 2023-12-15 | page:json_ld | 10105 | 11613 |

Notes:

- 3 of 5 failures are the outlet refusing a script: The Athletic (403, owned by NYT) and Seeking Alpha (403) block, CBS Sports answers 406. Polygon returned 404 (the 2023 URL is gone). Revyuh did not connect. These end in a reason, not a crash.
- Where the page was fetched, the extracted text is within about 10% of the dataset body in most cases (equal for BusinessWorld, TechCrunch, Advanced Science News). Shorter by 25 to 45% for Mashable, Business Today and The Roar (trafilatura dropped list or embedded blocks); longer for Sydney Morning Herald (+34%) and The Verge (+7%), where it keeps extra page text.
- Mashable's date came from a `<time>` tag and reads 2026-11-30 for a 2023 article: the live page was updated since. Pages that carry both a JSON-LD date and a visible updated time are safe; pages with only a `<time>` tag can be wrong. Editable in the UI (W-05).
- Sample is small (20) and from 2023 URLs; today's success rate on fresh URLs may differ. Not measured: robots.txt (not consulted, one request per URL), outlets behind consent walls in the EU.

## Add sources (live check, 2026-12-15, issues #17 to #19)

Three real URLs of the OpenAI story added to My workspace on HydraDB (`user_my`): all three `ready`, dates found on the page for all three (`page`), 1 extraction call for the three (packed), 5,578 tokens in, 3,390 out, about 7 s of model time, 19 relations written. Re-adding a URL with a tracking parameter cost 0 fetches, 0 calls. Asking "Is Sam Altman the CEO of OpenAI?" answered "No, the OpenAI board ousted CEO Sam Altman" with the 21 November TechCrunch article as source: correct for these three articles, which stop before his return on 22 November.

## Benchmark results (sample run, 2026-12-15, issues #32 and #34)

Measured with `make eval` (200-question seeded sample, graph and vector baseline, pinned `gemini-3.1-flash-lite`). The pinned model's free daily quota (500 requests a day) ran out, so **168 of 200 questions were completed by both systems** and 32 were not run; they are listed in `data/results/not_run.txt`. On those 168, graph 90 correct and vector 80, a difference that is not statistically significant (exact McNemar p=0.154). No claim over vector RAG is made. Full tables, per-type breakdown, latency, cost and what this does not show: [docs/results.md](results.md).

Replay limit: the committed cache replays the vector baseline from a clean clone with 0 provider calls; the graph side needs a HydraDB with the corpus (a SQLite store retrieves different passages, so about half the graph prompts miss the cache, D-134).

## Extraction precision (issues #10 and #27)

Measured 2026-12-15 by hand on the built-in graph (`extract.v2`, Gemini Flash-Lite, 609 articles, 1,908 kept relations). Full method, the 30 judged rows and the caveats are in `docs/extraction-spot-check.md`.

- 30 relations drawn with `random.Random(10)`, each judged against its quote and article. **Strict precision 15/30 = 50%** (Wilson 95% interval 33% to 67%); **lenient (correct + partial) 25/30 = 83%** (66% to 93%). With dates ignored, strict is 18/30 = 60%.
- RELATED_TO (181 of 1,908): a separate sample of 10 gave 2 correct, 6 partial, 2 wrong. Mostly a fallback where WORKS_AT fits.
- Biggest causes: ANNOUNCED used as a catch-all verb (0 of 4 correct), CEO_OF read as "leads" (198 of 327 CEO_OF quotes have no CEO or chief executive wording; 22 run Organization to Person), past roles stored as current (24 WORKS_AT quotes contain "former"), and dates (a month-only date stored as the 1st, a year padded by the `"jan" in quote` check, 95% of facts stamped with the publication date).

Fixes, the top three by expected impact on questions (`docs/DECISIONS.md` D-140 to D-146). **Applied to new ingests (user workspaces, rules `v3`), not to the built-in graph, which stays frozen to match the published benchmark.** The built-in ingest always runs rules `v2`; a replay over `cache/eval/` still keeps 1,908 relations (test in `tests/unit/test_extract_replay.py`).

| Fix | Rule (v3) | Offline effect on the 609 cached replies |
|---|---|---|
| 1 CEO_OF | needs CEO or "chief executive" in the quote, else WORKS_AT; Organization to Person swapped | 199 demoted, 23 swapped; CEO_OF 327 to 112 |
| 2 Tense and dates | no WORKS_AT or CEO_OF for former roles; month-only date uses the article date with `date_source`; month words matched as words; a publication-dated fact does not supersede a text-dated one | 26 former-role relations dropped; 16 month-only and 24 bare-year dates removed (of these, 21 relations changed date versus v2, including the Mojang case); guard dropped 2 per pack (11 more over the whole corpus) |
| 3 ANNOUNCED, RELATED_TO | ANNOUNCED with a Person or Organization object: WORKS_AT only with plays for, joins or signs with, else dropped; RELATED_TO dropped next to a specific relation for the same pair | 230 ANNOUNCED dropped, 1 retyped; RELATED_TO dropped 0 (no such pair exists in the built-in data) |

Before and after (`python scripts/rules_compare.py`, no model call, 212 cache hits, 0 misses; numbers in `data/results/rules_compare_summary.json`):

| | v2 (built-in) | v3 |
|---|---|---|
| kept relations | 1,908 | 1,642 |
| WORKS_AT | 469 | 646 |
| CEO_OF | 327 | 112 |
| ANNOUNCED | 328 | 99 |
| REPORTED / RELATED_TO | 226 / 181 | 227 / 181 |
| relations with a date from the text | 90 | 44 |

Offline spot-check of 10 changed relations (read the quotes): 7 right, 2 partly right, 1 wrong. Right: Zara McDonald "co-founder" no longer CEO of Shameless Media; Lidiane Jones swapped to CEO of Bumble and of Slack (the quotes say "Slack CEO Lidiane Jones", "started as CEO at Slack"); "former Citigroup Inc. banker" and "former Amazon executive Dave Clark" no longer current jobs; "Director: Clive Barker Cast: Andrew Robinson" and "A Haunting in Venice now streaming on Hulu" no longer ANNOUNCED. Partly: a CEO_OF that became a WORKS_AT is still wrong when the original endpoint was (José Leclerc and the Diamondbacks, who he pitches against; "Breakers coach Mody Maor" stored against New Zealand). Wrong: "Former Wikimedia Foundation CEO Katherine Maher has been appointed as the new CEO of Web Summit" lost the Web Summit role because the first draft of the former-role rule tied "former" to the subject. Fixed (the subject only binds when the object is not in the quote) and tested; 7 relations came back. A second read of all 26 former-role drops found one more error from the same family ("Judge Business School" matched "Awa Business School"), also fixed. Three month-only dates and one retyped ANNOUNCED were also read: removing the invented day is right, but "signed in May 2021" now carries the 2023 publication date, which is further from the truth in year; and "joining FaZe Clan" is a past job stored as current. These are the costs of the v3 date rule.

Not done, and why:

- Not measured: recall (facts the model missed), and the effect on answer quality. Re-measuring precision on v3 needs a new hand sample from a fresh extraction run; the quota is spent, so only the offline change counts above are real. They show how many relations change, not that the changed ones are now right beyond the 10 read.
- The single-valued guard only sees articles in the same extraction call. A fact from a later ingest still supersedes by date.
- Prompt-level suggestions (not applied, `extract.v2.txt` is frozen): say CEO_OF means the quote names the person CEO or chief executive; ask for a past-role flag instead of emitting former jobs; ask for the year or month of past events and no day when the text gives none; add a "plays for" example under WORKS_AT; say that match results are not COMPETES_WITH or ANNOUNCED and that ANNOUNCED needs a Product, Event, Law or Other object. These would go into `extract.v3` with a rerun when there is quota.

## Hosted copy (D-180 to D-188)

- The hosted copy runs SelfGraph's SQLite store, not HydraDB: free hosts cannot run the HydraDB container (HydraDB's own cloud is paid, from $25 a month). The benchmark, the demo video and the HydraDB numbers above were produced on HydraDB 0.5.0. SQLite retrieves different passages than HydraDB (see the benchmark note), so answers on the hosted copy can differ from the video.
- Storage is ephemeral: the app database, the graph file and every visitor's sources are lost when the service restarts or sleeps (Render's free web service sleeps after 15 idle minutes); the built-in graph is baked into the image at build time (about 3.5 minutes once, 0 provider calls) and copied at start, so a wake takes seconds, not minutes (D-220). Hugging Face Docker Spaces are not free: they need a PRO subscription (HTTP 402, 2026-12-15). Visitor workspaces are deleted after 24 h idle, at most 200 per instance.
- Model quota is shared or private, never free for everybody: with no key the site only replays 4 stored examples (see `docs/hosted-demo.md`); a visitor's own key spends that visitor's free tier; the optional owner demo key is capped at 30 calls a day, 5 per visitor.
- Not verified: the per-address caps behind the host's proxy (the number of `X-Forwarded-For` hops is assumed to be 1), speed under Render's 0.1 CPU free share, and the session cookie inside a third-party page frame (it is `SameSite=None; Secure`; the direct address is the safe link).
- The key panel keeps the visitor's key in `localStorage`, readable by any script on the page; the CSP allows only same-origin scripts.
