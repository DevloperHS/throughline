# Roadmap

Solo build. Order is build → name limits → fix → bench, from the PRD plan. Times are IST on Dec 14 and 15, 2026 and are targets: when they slip, the cut order at the bottom decides what goes. Each issue lists what it depends on; do not start an issue before its dependencies are merged.

Priority labels: **p0** never cut, **p1** needed for the demo flow, **p2** cut candidate (in cut order).

## Milestones

| Milestone | Target | Goal |
| --- | --- | --- |
| M0: Gate | Dec 14, 5:30 PM | HydraDB answers, LLM client works, free provider known. If HydraDB is not up by the gate, switch to Codespaces and keep building on SQLite. |
| M1: Core ask | Dec 14, 8:00 PM | Ask works on the built-in workspace: answer card with path, sources, citation check, abstain. |
| M2: Product loop | Dec 14, 11:30 PM | The full demo flow works once, even if ugly: add URLs, ask, watch, add newer article, flip, export brief, slider. |
| M3: Limits and fix | Dec 15, 4:00 AM (feature freeze) | Measure limits, fix the top three, polish edge cases, rehearse the flow. |
| M4: Bench | Dec 15, 7:00 AM (stop eval) | `make eval` on the 200 sample with committed cache (500 requests a day on the pinned model, D-047); full run best effort. |
| M5: Submit | Dec 15, 8:30 AM hard stop | README, write-up, video, X draft. Harsh submits by 9:00 AM. |
| Stretch | no date | Print view, conflict badge, static replay site if time remains. |

## Issues by milestone

| # | Title | Type | Pri | Depends on |
| --- | --- | --- | --- | --- |
| **M0: Gate** | | | | |
| 1 | Scaffold repo, CI and docs | infra | p0 | none |
| 2 | Choose free LLM provider and record limits | decision | p0 | none |
| 3 | HydraDB up and one article round-trip | spike | p0 | 1 |
| 4 | LLM client: disk cache, token bucket, ledger | feature | p0 | 1, 2 |
| 5 | Graph store layer and SelfGraph pin | feature | p0 | 1 |
| **M1: Core ask** | | | | |
| 6 | Corpus loader and built-in workspace | feature | p0 | 1, 5 |
| 7 | Hybrid extractor: spaCy candidates plus one LLM call | feature | p0 | 4, 6 |
| 8 | Graph writer with event time and source ids | feature | p0 | 5, 7 |
| 9 | Built-in ingest job (`make ingest`) | feature | p0 | 8 |
| 10 | Extraction quality spot-check on 30 triples | test | p1 | 7 |
| 11 | Answer pipeline with numbered citations and citation check | feature | p0 | 4, 5, 8 |
| 12 | Abstain state with related articles | feature | p0 | 11 |
| 13 | API service: workspaces, ask, history | feature | p0 | 11 |
| 14 | Web UI: ask box, answer card, path, sources, history | feature | p0 | 13 |
| 15 | Per-answer cost, latency and token footer | feature | p1 | 4, 11 |
| **M2: Product loop** | | | | |
| 16 | URL fetch, article extraction and date detection | feature | p0 | 1 |
| 17 | Add-sources pipeline: jobs, status rows, per-article cost | feature | p0 | 7, 8, 13, 16 |
| 18 | Quota meter, daily cap and queue on cap | feature | p1 | 4, 17 |
| 19 | Paste-text fallback, retry and editable date | feature | p1 | 17 |
| 20 | RSS and Atom feed input | feature | p2 | 17 |
| 21 | Watchlist: save, persist, refresh, verdict diff | feature | p0 | 11, 13 |
| 22 | Old vs new view with causing sources | feature | p0 | 17, 21 |
| 23 | Evidence brief Markdown export | feature | p0 | 11, 21 |
| 24 | As-of date slider | feature | p1 | 11, 14 |
| 25 | Choose demo articles and the flip article | spike | p0 | 16 |
| **M3: Limits and fix** | | | | |
| 26 | Measure limits and write `docs/limits.md` | docs | p0 | 10, 17, 22 |
| 27 | Fix the top three limits by measured impact | feature | p0 | 26 |
| 28 | UI polish and edge-case states | feature | p1 | 14, 17, 22 |
| 29 | Demo flow rehearsal and flip reproducibility | test | p0 | 22, 23, 24, 25 |
| **M4: Bench** | | | | |
| 30 | Eval harness: seeded sample, scorer, report | feature | p0 | 4, 11 |
| 31 | Vector RAG baseline | feature | p0 | 6, 30 |
| 32 | Run `make eval` on 200 and commit cache and results | test | p0 | 9, 30, 31 |
| 33 | Run `make eval-full` best effort | test | p2 | 32 |
| 34 | Clean-checkout cache replay check | test | p0 | 32 |
| **M5: Submit** | | | | |
| 35 | README "Built for $0", write-up and go-to-market | docs | p0 | 32 |
| 36 | Demo script and video | docs | p0 | 29 |
| 37 | X article draft | docs | p2 | 32 |
| 38 | Confirm submission format in Discord | decision | p1 | none |
| 39 | Static replay site on Cloudflare Pages | infra | p2 | 32 |
| **Stretch** | | | | |
| 40 | Print view of the brief | feature | p2 | 23 |
| 41 | Conflict badge | feature | p2 | 11 |

## Dependency graph

```mermaid
graph TD
  I1[#1 scaffold] --> I3[#3 HydraDB]
  I1 --> I4[#4 LLM client]
  I2[#2 provider] --> I4
  I1 --> I5[#5 graph store]
  I5 --> I6[#6 corpus]
  I4 --> I7[#7 extractor]
  I6 --> I7
  I5 --> I8[#8 writer]
  I7 --> I8
  I8 --> I9[#9 built-in ingest]
  I7 --> I10[#10 spot-check]
  I4 --> I11[#11 answer]
  I5 --> I11
  I8 --> I11
  I11 --> I12[#12 abstain]
  I11 --> I13[#13 API]
  I13 --> I14[#14 UI]
  I11 --> I15[#15 cost footer]
  I1 --> I16[#16 fetch]
  I7 --> I17[#17 add sources]
  I8 --> I17
  I13 --> I17
  I16 --> I17
  I17 --> I18[#18 quota]
  I17 --> I19[#19 paste text]
  I17 --> I20[#20 RSS]
  I11 --> I21[#21 watchlist]
  I13 --> I21
  I17 --> I22[#22 old vs new]
  I21 --> I22
  I11 --> I23[#23 brief]
  I21 --> I23
  I14 --> I24[#24 slider]
  I16 --> I25[#25 demo articles]
  I10 --> I26[#26 limits]
  I17 --> I26
  I22 --> I26
  I26 --> I27[#27 fixes]
  I22 --> I29[#29 rehearsal]
  I23 --> I29
  I24 --> I29
  I25 --> I29
  I11 --> I30[#30 eval harness]
  I30 --> I31[#31 baseline]
  I9 --> I32[#32 run eval]
  I31 --> I32
  I32 --> I33[#33 full eval]
  I32 --> I34[#34 replay check]
  I32 --> I35[#35 README]
  I29 --> I36[#36 video]
  I32 --> I39[#39 replay site]
```

## Critical path

`#1 → #4 → #7 → #8 → #11 → #13 → #14` gets ask working. `#16 → #17 → #21 → #22` is the demo's flip. `#30 → #31 → #32` is the proof. Anything not on these three chains is the first to slip.

## Checkpoints

| Time | Check |
| --- | --- |
| 5:30 PM | HydraDB gate (#3). Else Codespaces. |
| 8:00 PM | Ask works on the built-in workspace (#14). |
| 11:30 PM | Whole demo flow once, end to end (#22, #23, #24). |
| 4:00 AM | Feature freeze. Freeze prompts and sample ids. |
| 7:00 AM | Stop the eval run; report what finished. |
| 8:30 AM | Hard stop. Harsh submits by 9:00 AM. |

## Cut order if behind (cut from the top)

1. `make eval-full` (#33).
2. Static replay site (#39).
3. Print view (#40).
4. RSS input (#20).
5. As-of slider's "answer changed since this date" note, then slider polish (#24).
6. Per-article "stock calls" chip; show one workspace besides the built-in.
7. Paste-text fallback and quota meter UI (#18, #19); keep the cap in code.

**Never cut:** HydraDB-backed ask with path and sources (#11, #13, #14); the flip (#21, #22); adding a URL even one at a time (#17); the Markdown brief (#23); `make eval` on the 200 sample with cache (#30 to #32); the limits ledger (#26). If even these slip, cut in this order: ledger detail, brief fields, URL status polish. The eval and the flip stay.
