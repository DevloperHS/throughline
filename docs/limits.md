# Limits ledger

Measured limits of the product, one section per measurement. Add new sections below; keep numbers and the date they were taken.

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
