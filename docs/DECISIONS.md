# Decision log

Append only. Newest at the bottom. Each entry: ID, date, decision, why. To reverse a decision, add a new entry that supersedes it; do not edit old ones.

Anyone picking this project up cold: read this file, then `docs/SPEC.md`, then `docs/REQUIREMENTS.md`, then `docs/ROADMAP.md`, then your issue.

| ID | Date | Decision | Why |
| --- | --- | --- | --- |
| D-001 | 2026-12-14 | Build Throughline as a product (bring your own sources, watched questions, evidence brief). The MultiHop-RAG benchmark is the proof on a built-in workspace, not the product | PRD v3: v2 was a benchmark with a UI on one corpus |
| D-002 | 2026-12-14 | Stack is Python 3.11 with FastAPI for the API and services | SelfGraph, spaCy, fastembed and the eval tooling are Python; one language for everything on the backend |
| D-003 | 2026-12-14 | UI is one static page in vanilla JS served by the API, no build step | Fewest moving parts in a 17-hour build; nothing to compile or deploy |
| D-004 | 2026-12-14 | App state (workspaces, articles, jobs, watches, checks, call ledger) in one SQLite file | Free, local, survives restart, trivial to inspect |
| D-005 | 2026-12-14 | One extraction call per article, not the stock four calls per 512-token chunk | Stock needs about 14,940 calls for the corpus; no free tier covers it (PRD) |
| D-006 | 2026-12-14 | All LLM calls go through one client with a disk cache, token bucket and ledger. Benchmark cache `cache/eval/` is committed; user-workspace cache `.cache/` is not | Free reruns, reproducible eval, and demo ingestion cannot spend eval quota |
| D-007 | 2026-12-14 | Eval uses one pinned model, same prompt and settings for both systems; fallback chain is for extraction and UI only | Fair comparison |
| D-008 | 2026-12-14 | "Answer changed" means the normalised verdict differs from the last check. Wording changes do not count; abstain ↔ answered does | Avoids noisy flips |
| D-009 | 2026-12-14 | Old answers are reproduced with the known-at read, not from stored text alone | Keeps the "as the graph knew it then" claim honest |
| D-010 | 2026-12-14 | One graph namespace per workspace; no deletes (rebuild from cache) | Avoids HydraDB issues #1477 and #1478 and keeps benchmark data clean |
| D-011 | 2026-12-14 | Solo workflow: one issue per branch (`<type>/<issue#>-<slug>`), one PR per issue, squash merge after CI is green, Conventional Commits | Same discipline as the reference repo; history judges can read |
| D-012 | 2026-12-14 | No AI attribution lines in commits, PRs or files; commits authored as the repo owner | Owner's rule |
| D-013 | 2026-12-14 | CI runs lint, unit and integration tests with a fake LLM, a docs gate and commit hygiene. It never calls a real provider | Keeps CI free, fast and deterministic |
| D-014 | 2026-12-14 | Heavy dependencies (spaCy, fastembed, SelfGraph) are optional extras so CI stays under about 2 minutes | Faster feedback |
| D-015 | 2026-12-14 | Repo license stays Apache-2.0 (as created). Third-party code is copied only from MIT, Apache or BSD sources and listed in `NOTICE` | License hygiene |
| D-016 | 2026-12-14 | Repo is private until just before submission; make public before Harsh submits | Judges need it only at submission |
| D-017 | 2026-12-14 | Conflict badge, RSS input, print view, static replay site are stretch and cut in the order of ROADMAP.md | PRD cut order |
| D-018 | 2026-12-14 | Run HydraDB 0.5.0 in Docker on the owner's laptop (Docker Desktop, 16 CPU, 15 GB), loopback only, token in `.hydradb/auth-token`, anonymous usage reporting off. Start with `scripts/hydradb_start.sh` | The PRD's Debian box is not the dev machine; the laptop already has Docker and the image pulled. Verified: write, `as_of` read and restart persistence (issue #3). Codespaces stays the fallback |
| D-019 | 2026-12-14 | Extraction on `gemini-3.5-flash-lite`, 3 articles per call. Answers and eval pinned to `gemma-4-31b-it` with `thinkingLevel=minimal`. Fallbacks and limits in `config/providers.toml` | Real AI Studio limits: Gemma allows only 16K tokens a minute, so one-article calls would take about 2 h; Flash-Lite has 250K TPM but only 500 requests a day, enough for about 203 packed calls and not for the eval |
| D-020 | 2026-12-14 | CI fails if `.env.example` holds a value for any key except the two non-secret settings | The API key was once saved into `.env.example` and committed by mistake; the key must be rotated |
| D-021 | 2026-12-14 | LLM client details: an explicit `model` is used alone (no fallback); eval purposes (prefix `eval`) always use `eval.pinned_model`, wait on 429 or daily quota up to a configurable max wait, and a different explicit model raises `ValueError`. Non-eval falls down the role chain after 4 attempts, a Retry-After over 120 s, or an exhausted daily quota. Cache lookup checks every model in the chain first. A repaired JSON reply is cached under the original prompt with summed tokens and seconds | Keeps eval fair and reproducible while letting extraction and the UI survive free-tier limits |
| D-022 | 2026-12-14 | TPM is counted with a 4-characters-per-token input estimate before the call and corrected to the real prompt token count after. RPD counters persist in `.cache/rate_state.json` and reset at midnight in the provider's configured timezone. `tzdata` is a Windows-only dependency because `zoneinfo` has no timezone database there | Gemma's 16K TPM binds before RPM; restarts must not reset the daily count |
