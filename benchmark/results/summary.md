# Eval summary

## Settings

- Date: 2026-12-15   mode: sample   questions: 200
- Model: gemini-3.1-flash-lite (pinned: gemini-3.1-flash-lite); temperature 0.0, max output tokens 120; same for both systems
- Prompt: answer.v1 sha256:8f6b2e99149271df
- Evidence budget: 4000 tokens in the prompt for both systems; graph retrieval budget 6000 tokens, seeds k=20, depth 3, rerank lexical; vector top-k=7 chunks
- Chunks: 512 tokens, 64 overlap, embedder BAAI/bge-small-en-v1.5
- Seed 20261215; sample 200 (dev draw 30); dataset sha256 03cfb4926461f868...
- Coverage: 168 of 200 questions completed by both systems; 32 not run because the pinned model's free daily quota ran out; the unfinished questions are listed in data/results/not_run.txt.

## Accuracy (run questions only)

Accuracy is correct over the questions the system actually answered; `not_run` questions (quota ran out) are not counted as wrong. `Errors` are real, non-quota failures, which count as wrong.

| System | Slice | Correct / run | Accuracy | 95% Wilson | Not run | Abstain rate | Errors |
| --- | --- | --- | --- | --- | --- | --- | --- |
| graph | overall | 90 / 168 | 53.6% | 46.0% to 60.9% | 32 | 51.8% | 0 |
| graph | comparison_query | 17 / 55 | 30.9% | 20.3% to 44.0% | 12 | 56.4% | 0 |
| graph | inference_query | 41 / 55 | 74.5% | 61.7% to 84.2% | 9 | 25.5% | 0 |
| graph | temporal_query | 11 / 37 | 29.7% | 17.5% to 45.8% | 9 | 56.8% | 0 |
| graph | null_query | 21 / 21 | 100.0% | 84.5% to 100.0% | 2 | 100.0% | 0 |
| vector | overall | 80 / 169 | 47.3% | 40.0% to 54.8% | 31 | 54.4% | 0 |
| vector | comparison_query | 16 / 56 | 28.6% | 18.4% to 41.5% | 11 | 50.0% | 0 |
| vector | inference_query | 32 / 55 | 58.2% | 45.0% to 70.3% | 9 | 41.8% | 0 |
| vector | temporal_query | 12 / 37 | 32.4% | 19.6% to 48.5% | 9 | 56.8% | 0 |
| vector | null_query | 20 / 21 | 95.2% | 77.3% to 99.2% | 2 | 95.2% | 0 |

## Paired view (questions both systems completed)

The same questions for both systems. `Graph only` and `Vector only` are the discordant pairs; the p-value is an exact two-sided McNemar (binomial) test on them. Per-type rows are not corrected for testing four slices.

| Slice | Paired n | Graph correct | Vector correct | Both right | Graph only | Vector only | Neither | McNemar p |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| overall | 168 | 90 | 80 | 65 | 25 | 15 | 63 | 0.1539 |
| comparison_query | 55 | 17 | 16 | 9 | 8 | 7 | 31 | 1.0000 |
| inference_query | 55 | 41 | 32 | 28 | 13 | 4 | 10 | 0.0490 |
| temporal_query | 37 | 11 | 12 | 8 | 3 | 4 | 22 | 1.0000 |
| null_query | 21 | 21 | 20 | 20 | 1 | 0 | 0 | 1.0000 |

## Is the completed subset representative?

| Type | In the 200 sample | Completed by both | Share of sample | Share of completed |
| --- | --- | --- | --- | --- |
| comparison_query | 67 | 55 | 33.5% | 32.7% |
| inference_query | 64 | 55 | 32.0% | 32.7% |
| temporal_query | 46 | 37 | 23.0% | 22.0% |
| null_query | 23 | 21 | 11.5% | 12.5% |

The completed questions keep the sample's type mix: the largest share difference is 1.0 percentage points. The unfinished ones were simply the last in the run order when the quota ended, so the completed subset is a reasonable stand-in for the sample, but it is not the sample.

## Null slice and evidence

| System | Null abstained | Abstain precision | Evidence-hit rate |
| --- | --- | --- | --- |
| graph | 21 / 21 | 24.1% | 69.5% |
| vector | 20 / 21 | 21.7% | 58.1% |

## Cost and latency

| System | Tokens in / q | Tokens out / q | Spend | List-price equiv. / q | Uncached n | Wall p50 / p95 (s) | LLM p50 / p95 (s) | Replayed n | Replay p50 (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| graph | 6476.6 | 53.9 | $0.00 | n/a | 168 | 11.86 / 35.09 | 2.91 / 15.71 | 0 | n/a |
| vector | 3588.6 | 23.2 | $0.00 | n/a | 169 | 4.11 / 24.63 | 2.04 / 13.50 | 0 | n/a |

Latency uses uncached calls only (at least one real provider call); replayed cache hits are listed separately. Extraction and indexing tokens are reported by the ingest summary and the vector index build (0 LLM calls), not here.

Claim: none. This is the sample run, not the full set. On the 168 questions both systems completed, graph 90/168 vs vector 80/168; the difference is not statistically significant at the 5% level (exact McNemar p=0.154, 25 graph-only vs 15 vector-only).

Notes on what this does and does not show:
- MultiHop-RAG has no official train/test split. Numbers here come from a seeded, stratified
  sample (`data/sample_ids.json`, seed in the header) and, only if it was run, the full set of
  2,556 questions. The 30-question dev draw is the only data used for tuning; nothing was tuned
  on the sample after its first full run.
- Per-type results are reported as they are, including the types where the graph loses.
- Questions the pinned model had no quota left to answer are `not_run`, listed in `not_run.txt`
  and left out of accuracy; they are not counted as wrong and no other model filled them in.
- "Beats vector RAG" is claimed only if the graph wins overall on the full set. A sample result
  is an estimate with the interval shown, not that claim.
- Scoring is automatic (see `eval/scoring.py`): a few gold answers are comparison words
  (Before, Larger) that the answer prompt does not ask for, which costs both systems equally.

