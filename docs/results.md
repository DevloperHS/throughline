# Benchmark results

Throughline's graph pipeline against a plain vector-RAG baseline on MultiHop-RAG, run on the built-in workspace with the pinned model `gemini-3.1-flash-lite` (D-047). Everything below is generated from `data/results/questions.csv` by `python -m throughline.eval.report` and re-checked by a separate script, `scripts/check_results.py`.

## Coverage: 168 of 200 questions

**168 of 200 questions were completed by both systems.** 32 were not run because the pinned model's free daily quota (500 requests a day) ran out; the unfinished questions are listed in `data/results/not_run.txt`. Graph ran 168 questions and vector 169 (31 not run). Those rows are `not_run`, not wrong: they are left out of every accuracy figure, and no other model filled them in (the pinned model is part of the setup, D-047). Why it happened and what we learned is in D-132.

The completed questions keep the sample's type mix, so the subset is a fair stand-in for the sample (but it is not the full sample, and the sample is not the full 2,556-question set):

| Type | In the 200 sample | Completed by both | Share of sample | Share of completed |
| --- | --- | --- | --- | --- |
| comparison_query | 67 | 55 | 33.5% | 32.7% |
| inference_query | 64 | 55 | 32.0% | 32.7% |
| temporal_query | 46 | 37 | 23.0% | 22.0% |
| null_query | 23 | 21 | 11.5% | 12.5% |

The unfinished questions were simply the last ones in the run order when the quota ended (the 63 error rows are the final 63 rows of the file), not a hand-picked set.

## Settings

Same for both systems: model `gemini-3.1-flash-lite`, prompt `answer.v1`, temperature 0.0, max output tokens 120, evidence budget 4,000 tokens in the prompt. Only retrieval differs: the graph uses SelfGraph on HydraDB (budget 6,000 tokens, 20 seeds, depth 3, lexical rerank); the vector baseline uses the same article text in 512-token chunks (64 overlap), `BAAI/bge-small-en-v1.5` embeddings and the top 7 chunks. Seed 20261215; the 30-question dev draw is the only data used for tuning. Full settings: `data/results/settings.json`.

## Accuracy

Correct over the questions each system actually answered, with 95% Wilson intervals.

| System | Slice | Correct / run | Accuracy | 95% Wilson | Not run | Abstain rate |
| --- | --- | --- | --- | --- | --- | --- |
| graph | overall | 90 / 168 | 53.6% | 46.0% to 60.9% | 32 | 51.8% |
| graph | comparison_query | 17 / 55 | 30.9% | 20.3% to 44.0% | 12 | 56.4% |
| graph | inference_query | 41 / 55 | 74.5% | 61.7% to 84.2% | 9 | 25.5% |
| graph | temporal_query | 11 / 37 | 29.7% | 17.5% to 45.8% | 9 | 56.8% |
| graph | null_query | 21 / 21 | 100.0% | 84.5% to 100.0% | 2 | 100.0% |
| vector | overall | 80 / 169 | 47.3% | 40.0% to 54.8% | 31 | 54.4% |
| vector | comparison_query | 16 / 56 | 28.6% | 18.4% to 41.5% | 11 | 50.0% |
| vector | inference_query | 32 / 55 | 58.2% | 45.0% to 70.3% | 9 | 41.8% |
| vector | temporal_query | 12 / 37 | 32.4% | 19.6% to 48.5% | 9 | 56.8% |
| vector | null_query | 20 / 21 | 95.2% | 77.3% to 99.2% | 2 | 95.2% |

Vector completed one more question than graph (169 against 168), so the single-system rows are not on exactly the same questions. The paired view below fixes that.

## Paired view: the same 168 questions for both systems

| Slice | Paired n | Graph correct | Vector correct | Both right | Graph only | Vector only | Neither | McNemar p |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| overall | 168 | 90 | 80 | 65 | 25 | 15 | 63 | 0.1539 |
| comparison_query | 55 | 17 | 16 | 9 | 8 | 7 | 31 | 1.0000 |
| inference_query | 55 | 41 | 32 | 28 | 13 | 4 | 10 | 0.0490 |
| temporal_query | 37 | 11 | 12 | 8 | 3 | 4 | 22 | 1.0000 |
| null_query | 21 | 21 | 20 | 20 | 1 | 0 | 0 | 1.0000 |

The p-value is an exact two-sided McNemar (binomial) test on the discordant pairs, implemented without scipy.

**On the 168 completed questions graph got 90 right and vector 80. The difference is not statistically significant (exact McNemar p=0.154).** Both systems are right on 65 questions and both wrong on 63; graph alone wins 25 and vector alone wins 15. We make no "beats vector RAG" claim: that claim needs a win on the full set (SPEC section 10), and this is a partial sample.

### Per type: where graph wins, ties and loses

- **Inference:** graph is ahead, 41 against 32 of 55 (74.5% against 58.2%). This is the one slice with a nominal p below 0.05 (0.049), but it is one of four slices tested without correction, so treat it as a lead worth checking on the full set, not a finding.
- **Comparison:** a tie within noise, 17 against 16 of 55; both systems are low (about 30%).
- **Temporal:** graph loses, 11 against 12 of 37 (vector ahead by one question). This is not a significant difference either way.
- **Null:** graph abstained correctly on 21 of 21 run null questions and vector on 20 of 21. This slice rewards abstaining, and both systems abstain on about half of all questions (51.8% and 54.4%), so a high null score comes with many abstains on answerable questions. Abstain precision (the share of abstains that were on null questions) is 24.1% for graph and 21.7% for vector.

## Cost and latency

| System | Tokens in / q | Tokens out / q | Spend | List-price equiv. / q | Wall p50 / p95 (s) | LLM p50 / p95 (s) |
| --- | --- | --- | --- | --- | --- | --- |
| graph | 6,476.6 | 53.9 | $0.00 | n/a | 11.86 / 35.09 | 2.91 / 15.71 |
| vector | 3,588.6 | 23.2 | $0.00 | n/a | 4.11 / 24.63 | 2.04 / 13.50 |

Spend is $0.00 (free tier). The list-price column is `n/a` because no verified price for the model is configured; we did not invent one. Latency uses only questions that made at least one real provider call (168 graph, 169 vector); the graph's wall time includes HydraDB retrieval (about 3 to 9 s) on top of the model call. The graph sends about 1.8 times the input tokens of vector because it fills the evidence budget with six passages. Evidence-hit rate (gold supporting articles found in the retrieved evidence): graph 69.5%, vector 58.1%. Extraction and indexing tokens are reported separately (`data/results/ingest_builtin_summary.json`, and 0 LLM calls for the vector index build).

## What this shows and what it does not

What it shows:

- On the questions both systems finished, the graph pipeline answered more questions correctly than the vector baseline (90 against 80), led most on inference questions, and was no better on comparison and temporal questions.
- Every number can be re-derived from the committed per-question file and the committed answer cache, and checked by a second script.

What it does not show:

- **It is not a win claim.** The sample is partial (168 of 200 questions, which are 6.6% of the 2,556-question full set), the overall difference is not statistically significant, and the full set has not been run.
- **One prompt version, one pass.** Everything uses prompt `answer.v1`, temperature 0, a single run; there is no repeat to measure run-to-run variation, and no tuning was done on the sample after its first run.
- **Free tier.** The pinned model is a free-tier Flash-Lite model with a 500-requests-a-day limit; results on a stronger model could differ for both systems.
- **The baseline is not identical in every step.** The graph pipeline retries once when its citation check fails; the vector baseline has no citation-check retry (D-073). This is a small advantage to the graph side that the setup does not remove.
- **Scoring is automatic and strict on yes/no.** An answer must start with yes or no for comparison and temporal questions, and a few gold answers are comparison words (Before, Larger) the prompt does not ask for, which costs both systems equally. A correct answer in other words counts as wrong. Both systems also abstain on about half of all questions, and an abstain on an answerable question is scored wrong.
- **Dataset limits.** MultiHop-RAG has no official train and test split; the sample is a seeded stratified draw from the single dataset (D-070).

The [`benchmark/`](../benchmark/) folder collects this report's reproduction steps, wrapper scripts and copies of these result files in one place (the harness code stays in `src/throughline/eval/`).

## Files

- `data/results/questions.csv`: one row per question and system (400 rows, 63 of them `not_run` quota errors, kept on purpose).
- `data/results/summary.md`, `summary.csv`, `settings.json`: the report; `data/results/not_run.txt`: the 32 unfinished questions.
- `cache/eval/`: every model reply used (640 files, 3.1 MB).
- `scripts/check_results.py`: independent recomputation of the headline numbers from the csv.

## Reproduce and replay (issue #34)

Regenerate the report from the committed rows (no model, no network): `python -m throughline.eval.report --mode sample`, then `python scripts/check_results.py`.

Replay the answers from the committed cache with every provider call blocked: `make eval-replay` (`bash scripts/verify_replay.sh`). It exits non-zero on any provider call or any answer, token or score that differs from `questions.csv`. What a stranger needs:

1. `pip install -e ".[dev,nlp,eval]"` and `python scripts/fetch_multihop.py` (the dataset, pinned by sha256).
2. Vector baseline: `make eval-index` (about 7 minutes, 0 LLM calls), then `python scripts/verify_replay.py --systems vector`.
3. Graph pipeline: a running HydraDB holding the corpus (`bash scripts/hydradb_start.sh`, then `make ingest`, which replays the committed extraction cache with 0 provider calls), then `python scripts/verify_replay.py --systems graph`. A SQLite store is not enough: it retrieves different passages, so about half of the graph prompts miss the cache (D-134).

Results of the check on a clean clone of this branch:

- Vector baseline, fresh `git clone` of this branch, index rebuilt there (443 s, 0 LLM calls): 169 rows replayed, **0 provider calls, 0 mismatches**.
- Graph pipeline, same clean clone, against the live HydraDB that holds the corpus (read-only): 168 rows replayed in 651 s, **0 provider calls, 0 mismatches** (answers, tokens, model, evidence hit and scores all equal the recorded rows).
- Graph pipeline on a SQLite store rebuilt in the clean clone from the committed extraction cache (`python -m throughline.ingest.builtin --backend sqlite`, 0 provider calls, 607 of 609 articles; two stay unwritten because of the D-040 SelfGraph `TypeError`): **fails**, 82 of 168 prompts differ from the recorded ones and would need a provider call. So SQLite is not a replay path for the graph numbers.

Not yet verified: building a fresh HydraDB from the committed extraction cache (`make ingest`) and replaying against that one. The ingest cache itself replays with 0 calls (shown by the SQLite run), but the graph replay above used the original HydraDB. This is the open gap in E-05.

The 63 not-run pairs have no cache entry; `make eval` on a fresh quota day would run only those and, with 0 calls for everything else, add them to the same files.
