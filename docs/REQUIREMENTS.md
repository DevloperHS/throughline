# Requirements matrix

Every requirement has an ID. Every issue names the IDs it covers. `Verify` is how we prove it. Update the Status column in the PR that changes it (`todo`, `wip`, `done`, `cut`). Source of each row: [prd.md](prd.md). Design: [SPEC.md](SPEC.md).

## Platform and gate

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| X-01 | HydraDB runs for $0 and one article round-trips (Docker on the box, else Codespaces) | `python scripts/hydradb_roundtrip.py` prints `ROUNDTRIP OK` | #3 | done |
| X-02 | Repo, CI, templates, docs exist; CI is green on `main` | Green run on `main` | #1 | done |
| X-03 | One LLM client: disk cache, token bucket, ledger, pinned model | Unit tests; second identical call is a cache hit with 0 network | #4 | done |
| X-04 | Free provider chosen, limits recorded in `config/providers.toml` | File committed with AI Studio numbers; one test call per model | #2 | done |
| X-05 | Graph store factory: SQLite for dev, HydraDB for prod, one namespace per workspace | Integration test on SQLite; live check on HydraDB | #5 | done |

## Workspaces and sources

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| W-01 | Two workspaces: built-in read-only (609 articles, Sep 26 to Dec 25 2023) and empty writable "My workspace"; switcher always visible; separate namespaces | API test + UI check; benchmark data untouched by user adds | #6, #14 | wip |
| W-02 | Add sources by pasting URLs, one per line | Add three fixture URLs, all reach `added` | #16, #17 | todo |
| W-03 | Per-URL status rows (queued → fetching → extracting → analysing → added) and plain failure reasons; one failure never stops others | Batch with one bad URL: others still added | #17 | todo |
| W-04 | Failed rows offer Retry and Paste text instead (title, date, text) | Manual: fail a URL, paste text, row becomes `added` | #19 | todo |
| W-05 | Published date from page, else feed, else user; "date unknown, using today" is editable | Unit tests for order; manual edit | #16, #19 | todo |
| W-06 | Added articles use the same hybrid pipeline as the built-in corpus; re-adding the same URL is a no-op with 0 calls | Ledger shows 0 calls on re-add | #7, #8, #17 | wip |
| W-07 | Each row and batch shows calls, tokens, seconds, "$0.00" and "stock pipeline would need N calls" | Manual + API field check | #17 | todo |
| W-08 | Quota meter shows today's calls vs cap; at cap new URLs queue "quota reached, resumes after reset" | Unit test with cap 1; manual | #18 | todo |
| W-09 | Plain GET only; JS-only, paywalled, non-HTML, 5 MB, non-English, zero-entry feed and homepage-redirect cases end in clear rows, not crashes or hung spinners | Fixture suite, one test per case | #16, #17 | todo |
| W-10 | RSS/Atom feed input adds up to 25 newest entries (stretch) | Fixture feed | #20 | todo |

## Ask and answer card

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| A-01 | Question box is first on screen with 3 example questions per workspace; empty workspace shows "Add sources to start" | Manual | #14 | todo |
| A-02 | Loading state; empty input not submittable; server error shows "Something failed, try again" and keeps the question | Manual + API error test | #13, #14 | todo |
| A-03 | Session history list; clicking re-shows the card without re-running | Manual; no new `llm_call` rows | #13, #14 | todo |
| A-04 | Card has short answer (Yes/No or entity where the question calls for it), path, sources | API schema test | #11, #14 | todo |
| A-05 | Every factual sentence carries `[n]` matching a source row | Test on 20 stored answers | #11 | todo |
| A-06 | Source row: number, title, outlet, date, URL, passage; clicking a path hop highlights its source rows | Manual | #14 | todo |
| A-07 | Citation check runs on every answer; retry once on failure; still failing shows a visible "citation check failed" badge with sentences | Unit test with a scripted bad answer | #11 | todo |
| A-08 | Path drawn left to right; more than 8 nodes collapses to 8 with "show all" | Unit test + manual | #11, #14 | todo |
| A-09 | Each card shows seconds, tokens in/out, "$0.00 spent (free tier); list-price equivalent $X" | API field check | #15 | todo |

## Time travel

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| T-01 | Slider spans the workspace's min and max published date, defaulting to latest | Manual; built-in range matches `corpus.json` | #24 | todo |
| T-02 | Moving it re-asks with `as_of`; path, answer and sources contain no article after the date | Test: assert max source date ≤ as_of | #24 | todo |
| T-03 | "Answer changed since this date" note with the later answer when verdicts differ | Test with two-date fixture | #24 | todo |
| T-04 | Date before any relevant article gives the abstain card, not an empty card | Test | #12, #24 | todo |

## Not in the sources

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| N-01 | Ungrounded terms or no evidence → "Insufficient information in these sources", what is missing, related articles labelled "related, not answering" | Test with an unknown-entity question | #12 | todo |
| N-02 | Eval null slice (301 null queries) counts correct only on abstain | Eval scorer unit test | #30, #32 | todo |
| N-03 | Abstain looks different from errors and citation failures | Manual, three screenshots | #12, #14 | todo |

## Watched questions

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| V-01 | Watch this question on any answer card; watchlist shows latest verdict, last checked, source count; survives restart | Restart test | #21 | todo |
| V-02 | Refresh re-answers all watches; shows estimated calls first (at most one per watch; unchanged context = cache hit) | Estimate equals actual calls | #21 | todo |
| V-03 | Answer changed = normalised verdict differs; wording-only change does not; abstain ↔ answered does | Unit tests for diff | #21 | todo |
| V-04 | Changed question shows old vs new side by side (verdict, answer, citations) and the new source(s) that caused it | Fixture flip scenario | #22 | todo |
| V-05 | Old answer reproduced with known-at read; single-value relation shows "superseded" when it applies | Integration test | #22 | todo |
| V-06 | Unwatch keeps history visible in the brief | Test | #21, #23 | todo |
| V-07 | Refresh with nothing new says so with 0 calls; quota hit marks the rest "not checked yet" | Two tests | #21 | todo |

## Evidence brief

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| B-01 | Export brief on any answer card and on a flipped watch; one-click Markdown download | Manual | #23 | todo |
| B-02 | Brief has question, workspace, as-of, generation time, answer, verdict, path, numbered citations with quote, citation-check result, model, tokens, "$0.00", watch history | Snapshot test | #23 | todo |
| B-03 | Every `[n]` in the answer matches a numbered citation; abstain exports say so | Test | #23 | todo |
| B-04 | Print-friendly view of the same brief (stretch) | Manual | #40 | todo |

## Eval

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| E-01 | Benchmark runs only on the built-in workspace | Runner refuses other namespaces | #30 | todo |
| E-02 | `make eval` (seeded 500) and `make eval-full` (2,556); same seed gives same ids, committed | Run twice; diff `sample_ids.json` | #30, #32, #33 | todo |
| E-03 | Vector RAG baseline: same text, chunk size, top-k, answer model and prompt; only retrieval differs; settings printed first | Output header | #31 | todo |
| E-04 | Per-question tokens, spend $0, list-price equivalent; latency p50/p95 on uncached calls; extraction cost separate | Report columns | #30, #32 | todo |
| E-05 | Every call cached; rerun from committed cache reproduces accuracy and tokens for free; `make eval-fresh` bypasses | Clean-checkout replay | #4, #9, #34 | wip |
| E-06 | Same pinned model, prompt template, temperature, max tokens for both systems; no fallback in eval | Config check + test | #4, #30 | todo |
| E-07 | Per-question results file committed | File in `data/results/` | #32 | todo |
| E-08 | Write-up states: no official split, seeded sample plus full set, no tuning after first full run | Text check in README | #35 | todo |

## Limits ledger

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| L-01 | `docs/limits.md` lists each limit, the measurement, the fix and before/after; minimum entries per SPEC §11 | File review | #26 | todo |
| L-02 | Each fix is a commit; the ledger links it | Links resolve | #27 | todo |
| M-01 | Time to first answer on three added URLs measured and shown | Number in ledger | #26 | todo |
| M-02 | Fetch success rate on about 20 real URLs, with reasons for each failure | Table in ledger | #26 | todo |
| M-03 | Flip reproduces from cache on a clean run; five unchanged watches report "no change" | Script output | #29 | todo |

## Submission

| ID | Requirement | Verify | Issue | Status |
| --- | --- | --- | --- | --- |
| S-01 | README with "Built for $0": stack, limits hit, fixes, cost per question | Review | #35 | todo |
| S-02 | Write-up fields (problem, what it does, HydraDB + SelfGraph use, numbers, who pays) and go-to-market paragraph | `docs/submission/writeup.md` | #35 | todo |
| S-03 | Demo video of 3 minutes or less, live against real HydraDB, flip shown, honest about any fixture | Duration check | #36 | todo |
| S-04 | X article draft (posting is Harsh's call) | File exists | #37 | todo |
| S-05 | Submission format and fields confirmed in Discord | Note in issue | #38 | todo |
| S-06 | Static replay site (stretch) | URL loads | #39 | todo |
| S-07 | Clean-machine instructions: HydraDB start, env, `make ingest`, `make app`, `make eval` | Follow them on a fresh clone | #35 | todo |
| S-08 | Demo articles chosen; labelled fixture if no real flip found by 7 PM | Decision recorded | #25 | todo |
