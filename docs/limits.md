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
