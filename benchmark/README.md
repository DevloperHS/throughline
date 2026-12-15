# Throughline benchmark harness

This folder is the entry point for reproducing the Throughline benchmark: the results, the checks
and one wrapper script per reproduction level. **The harness code itself has not moved**; it stays
in [`src/throughline/eval/`](../src/throughline/eval/) (sample, scorer, runner, report, and the two
systems under `systems/`), with the replay verifier in [`scripts/`](../scripts/). The files here
call it, they do not copy it.

## What it measures

Throughline's graph pipeline (SelfGraph on HydraDB) against a plain vector-RAG baseline, both
answering questions from the same 609 news articles with the same model.

**The claim.** On the 168 questions that both systems finished, the graph pipeline answered 90
correctly and the vector baseline 80. That difference is not statistically significant (exact
McNemar p=0.154). Every number can be re-derived from the committed per-question file and the
committed model replies.

**The non-claim.** We do not claim Throughline beats vector RAG. The run is partial (168 of 200
sample questions, which are 6.6% of the 2,556-question set), the full set has not been run, and
there is one prompt version and one pass. The one slice below 0.05 (inference, p=0.049) is one of
four slices tested without correction. Full caveats: [docs/results.md](../docs/results.md).

## Dataset

[MultiHop-RAG](https://huggingface.co/datasets/yixuantt/MultiHopRAG) (Tang and Yang, arXiv:2401.15391).
609 articles and 2,556 questions of four types: comparison, inference, temporal, null.

- License: Open Data Commons Attribution License (ODC-By) 1.0. The articles stay the copyright of
  their publishers; see [NOTICE](../NOTICE). The files are not committed: `python scripts/fetch_multihop.py`
  downloads them into `data/raw/` and checks the hashes.
- `corpus.json` sha256 `20b61b5ab84de84a927420c5d265b7ec8d859ae49980699958a787ade9e4d28f`
- `MultiHopRAG.json` sha256 `03cfb4926461f868684903aadc8024447bdda5bb3f6804741424cce338515bff`
  (the second value is also `dataset_sha256` in `results/settings.json`; both are pinned in `config/workspaces.toml`).
- There is no official train and test split (D-070).

## Systems compared, and what is held equal

| | Graph (Throughline) | Vector baseline |
| --- | --- | --- |
| Retrieval | SelfGraph on HydraDB: 20 seeds, depth 3, lexical rerank, 6,000-token retrieval budget | `BAAI/bge-small-en-v1.5` embeddings, top 7 chunks, same article text in 512-token chunks (64 overlap) |
| Citation check | one retry when it fails | none (D-073); a small advantage to the graph side |

Held equal: model `gemini-3.1-flash-lite` (pinned, D-047), prompt `answer.v1`, temperature 0.0, max
output tokens 120, 4,000-token evidence budget in the prompt, the same questions and the same scorer.
Only retrieval differs. The built-in graph was extracted with rules `v2` and stays frozen so the
benchmark replays unchanged (D-145). Full settings: [results/settings.json](results/settings.json).

## Sample design

Seeded stratified draw from the single dataset: seed `20261215`, 200 questions (67 comparison, 64
inference, 46 temporal, 23 null), written to `data/sample_ids.json`. A separate 30-question dev draw
is the only data used for tuning. The 168 completed questions keep the type mix (55, 55, 37, 21).

## Results

Copied from [docs/results.md](../docs/results.md). Source files: [results/](results/).

Correct over the questions each system answered, 95% Wilson intervals:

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

Paired view, the same 168 questions for both systems:

| Slice | Paired n | Graph correct | Vector correct | Both right | Graph only | Vector only | Neither | McNemar p |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| overall | 168 | 90 | 80 | 65 | 25 | 15 | 63 | 0.1539 |
| comparison_query | 55 | 17 | 16 | 9 | 8 | 7 | 31 | 1.0000 |
| inference_query | 55 | 41 | 32 | 28 | 13 | 4 | 10 | 0.0490 |
| temporal_query | 37 | 11 | 12 | 8 | 3 | 4 | 22 | 1.0000 |
| null_query | 21 | 21 | 20 | 20 | 1 | 0 | 0 | 1.0000 |

Cost and latency: graph 6,476.6 tokens in and 53.9 out per question, wall p50 / p95 11.86 s / 35.09 s;
vector 3,588.6 in and 23.2 out, 4.11 s / 24.63 s. Spend $0.00 (free tier).

### Why 168 of 200

**168 of 200 questions were completed by both systems.** The pinned model's free daily quota
(500 requests a day) ran out near the end of the run: the day's budget had also been spent on live
checks of other work (D-132). The 32 unfinished questions were the last ones in the run order, not a
hand-picked set. They are recorded as `not_run` (63 error rows over both systems, kept on purpose in
`questions.csv`), left out of every accuracy figure, and never filled in by another model. Graph ran
168 questions and vector 169. The list is in [results/not_run.txt](results/not_run.txt):

- Not run by both systems (31): q2143, q2155, q2170, q2180, q2190, q2261, q2272, q2276, q2285,
  q2291, q2294, q2311, q2312, q2316, q2328, q2334, q2336, q2349, q2352, q2379, q2388, q2407, q2408,
  q2453, q2489, q2506, q2513, q2527, q2530, q2536, q2537.
- Not run by graph only (1): q2076.

## Reproduce

Setup once: Python 3.11, `pip install -e ".[dev,graph,fetch,nlp,eval]"`, then
`python scripts/fetch_multihop.py` (checks the sha256 above). On Windows without `make` or `bash`,
use the `.ps1` wrappers, which call the same Python commands that the Makefile targets call.

Check the committed numbers first (stdlib only, no model, no network, seconds):

```
python benchmark/check_results.py        # prints the recomputed numbers and PASS or FAIL
```

| Level | What it does | Wrapper | Make target |
| --- | --- | --- | --- |
| A | Verify only: replay the committed answers with every provider call blocked | `benchmark/run_replay.sh` or `.ps1` | `make eval-replay` (`scripts/verify_replay.sh`) |
| B | Run the 32 unfinished questions on a fresh quota day | `benchmark/run_sample.sh` or `.ps1` | `make eval` |
| C | The full 2,556-question set | `benchmark/run_full.sh` or `.ps1` | `make eval-full` |

### A. Verify only, 0 model calls

Needs no API key. Re-answers every recorded (question, system) pair from `cache/eval/` and compares
answer, tokens, model, evidence hit and score with `questions.csv`; it exits non-zero on any
provider call or mismatch (`scripts/verify_replay.py`).

1. Vector side: build the index once (`make eval-index`, about 7 minutes, 0 LLM calls; 443 s on the
   clean-clone check), then `python scripts/verify_replay.py --systems vector`. Result recorded in
   docs/results.md: 169 rows, 0 provider calls, 0 mismatches.
2. Graph side: needs a running HydraDB holding the corpus: `bash scripts/hydradb_start.sh` (Docker),
   then `make ingest`, which replays the committed extraction replies and makes 0 provider calls. Then
   `python scripts/verify_replay.py --systems graph --backend hydradb --concurrency 2`. Result recorded:
   168 rows in 651 s, 0 provider calls, 0 mismatches. A SQLite store is not enough: it retrieves
   different passages and 82 of 168 prompts miss the cache (D-134). `SKIP_GRAPH=1` checks the
   vector side only.

### B. The unfinished 32 questions

On a fresh quota day, `make eval` (or `benchmark/run_sample.*`) runs the same 200-question sample for
both systems. Everything already in `cache/eval/` replays with 0 calls, so only the 63 not-run pairs
need the model: at least 63 requests plus retries, well inside 500 a day. Needs `GEMINI_API_KEY` in
`.env` or the environment, the vector index and the HydraDB from level A. It adds the new rows to
`data/results/`; regenerate the report with `python -m throughline.eval.report --mode sample`, run
`python scripts/check_results.py`, and copy the files into `benchmark/results/` if you want them here.
`make eval-fresh` ignores the cache and needs live quota for all 400 pairs, which does not fit one day.

### C. The full 2,556 questions

`make eval-full` (or `benchmark/run_full.*`). That is 2,556 x 2 = 5,112 calls before retries, against
500 requests a day: about 10 days on the free tier. Run the same command each quota day; finished
questions replay from the cache and the run continues. Reserve the quota for the benchmark alone: the
shared day is what cut the sample short (D-132).

### Expected runtimes and hardware

| Step | Time | Source |
| --- | --- | --- |
| `check_results.py` | seconds | run here |
| Vector index build | about 7 minutes (443 s), CPU, 0 LLM calls | docs/results.md |
| Vector replay, 169 rows | not recorded separately | |
| Graph replay, 168 rows | 651 s on a running HydraDB | docs/results.md |
| `make ingest` (replay of extraction cache) | not recorded; spaCy runs on every article, so allow a while | README |
| Live graph ask | p50 11.86 s, p95 35.09 s (3 to 9 s of that is HydraDB retrieval) | summary.md |

Hardware: CPU only, no GPU, no paid service. The reference runs were on a Windows 11 laptop with
Docker for HydraDB; exact CPU, RAM and disk figures were not recorded, so no memory requirement is
claimed.

## Known gaps

- Partial run: 168 of 200 questions; the full set was not run.
- Not yet verified: replaying against a HydraDB freshly built by `make ingest` (the graph replay
  check used the original HydraDB). This is the open gap in E-05.
- One prompt version (`answer.v1`), one pass, one free-tier model; no run-to-run variation measured.
- Automatic scoring is strict on yes/no answers; both systems abstain about half the time.
- The baseline has no citation-check retry (D-073).
- The built-in graph uses extraction rules `v2` (strict precision 50%, lenient 83% on 30 hand-checked
  relations); newer rules apply only to new sources.
- Two of 609 articles do not write on a SQLite rebuild (SelfGraph `TypeError`, D-040).
- More: [docs/limits.md](../docs/limits.md).

## Files

- [results/](results/): copies of `data/results/` (summary, settings, not-run list, per-question rows).
- `check_results.py`: stdlib recomputation of the headline numbers, PASS or FAIL against `summary.csv`
  (wraps `scripts/check_results.py`).
- `run_replay`, `run_sample`, `run_full` (`.sh` and `.ps1`): thin wrappers.
- Not here, by design: `src/throughline/eval/` (harness), `cache/eval/` (640 model replies, 3.1 MB),
  `data/sample_ids.json` (the seeded ids), `docs/results.md` (full report).
