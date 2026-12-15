# Throughline

Throughline answers questions from the news sources you give it, and tells you when a new article changes an answer. Ask "Is Sam Altman the CEO of OpenAI?", get an answer with the chain of connections behind it and numbered citations. Mark the question as watched. When a later article changes the answer, Throughline shows the old answer next to the new one and names the article that caused the change. When the sources do not say, it says "Insufficient information in these sources" instead of guessing. Any answer exports as a dated evidence brief.

It was built for "Prove It", the HydraDB hackathon, on free tiers only: no card, $0.00 spent. Everything it knows is stored as a versioned graph on [HydraDB](https://github.com/hydra-db) through SelfGraph.

![Answer card in the app](docs/img/desktop-answer.png)

## Built for $0

| Piece | What we used | Free limit that mattered |
| --- | --- | --- |
| Graph database | HydraDB 0.5.0 in a local Docker container | none (runs on your machine) |
| Graph layer | SelfGraph, pinned by commit (see `pyproject.toml`) | none |
| LLM | Gemini API free tier. Extraction: `gemini-3.5-flash-lite`. Benchmark answers: `gemini-3.1-flash-lite` | 15 requests a minute, 250K tokens a minute, 500 requests a day per model |
| Entity candidates | spaCy `en_core_web_sm` (local) | none |
| Vector baseline embeddings | `BAAI/bge-small-en-v1.5` via fastembed (local, 0 LLM calls) | none |
| App | FastAPI and one static page, SQLite for app state | none |

Cost of building the 609-article graph (from `data/results/ingest_builtin_summary.json`):

| | Throughline | Stock SelfGraph extraction (estimate) |
| --- | --- | --- |
| LLM calls | 213 | 13,428 |
| Tokens in / out | 1.52M / 0.41M | not estimated |
| Spend | $0.00 | n/a |

We send one extraction call per article (three articles packed per call) instead of the stock four calls per 512-token chunk. The app shows $0.00 spent on every answer. List-price equivalents are not shown because we did not verify a price for the models and did not invent one.

The free tier shaped the design and cost us accuracy and time. The honest list is in [docs/limits.md](docs/limits.md): a 500-requests-a-day limit that left the benchmark partial, 74 "high demand" 503 errors during ingest, and HydraDB reads that make a graph answer about three times slower than the vector baseline at the median (11.86 s against 4.11 s).

## Hosted demo

Try it without installing anything: [add live URL]. With no key the four example questions replay stored answers; paste your own free Gemini key to ask your own questions and add sources. The hosted copy runs SelfGraph's SQLite backend (free hosts cannot run the HydraDB container); the benchmark and the demo ran on HydraDB 0.5.0. The planned host is Render's free web service (Hugging Face Docker Spaces need a PRO subscription); it sleeps after 15 idle minutes and wakes in about a minute. How to deploy it: [docs/deploy.md](docs/deploy.md); what visitors see: [docs/hosted-demo.md](docs/hosted-demo.md).

## Screenshots

| | |
| --- | --- |
| ![Home](docs/img/desktop-home.png) | ![Dark theme](docs/img/desktop-dark-answer.png) |
| ![Watched question flips](docs/img/watch-flip.png) | ![As-of slider](docs/img/as-of-slider.png) |

![Phone layout](docs/img/mobile-answer.png)

## What is built

Status comes from [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md). "Partly" means built and tested, with at least one row not yet marked done.

- Two workspaces: a read-only built-in one (609 MultiHop-RAG articles, Sept to Dec 2023) and an empty "My workspace" you fill yourself. Built.
- Add sources by pasting URLs: fetch, extract text, find the publication date, extract relations, write to the graph. Per-URL status, failure reasons, Retry and Paste text instead, an editable date, a daily quota meter. Partly built.
- Ask a question: answer with a path through the graph, numbered sources with passages, a citation check, and a "The sources don't say" card when evidence is missing. Partly built.
- Watched questions: refresh re-asks only when new articles arrived, flags a changed answer, shows old against new and the article that caused it. Partly built.
- As-of date and slider: answer using only articles published on or before a date. Partly built.
- Evidence brief: Markdown renderer and API, and a print view. Built on the API side; the one-click button on cards is not marked done in the matrix.
- Benchmark against a vector-RAG baseline on the built-in workspace, with a replay check. Built; the run is partial (see below).
- RSS and Atom feed input (W-10): **not built**.
- Static replay site (S-06): **not built**. An as-of date earlier than any relevant article returning the abstain card (T-04) is also not marked done.

## Benchmark

Throughline's graph pipeline against a plain vector-RAG baseline on [MultiHop-RAG](https://huggingface.co/datasets/yixuantt/MultiHopRAG), on the built-in workspace, with one pinned model (`gemini-3.1-flash-lite`), the same prompt and settings for both. Only retrieval differs. Full tables, settings and caveats: [docs/results.md](docs/results.md).

**Partial run.** The sample is 200 questions chosen with a fixed seed. The pinned model allows 500 requests a day and the quota ran out, so **168 of 200 questions were completed by both systems**; the 32 left are listed in `data/results/not_run.txt` and are not counted as wrong.

| Slice (paired, n) | Graph correct | Vector correct | Graph only | Vector only | McNemar p |
| --- | --- | --- | --- | --- | --- |
| Overall (168) | 90 (53.6%) | 80 | 25 | 15 | 0.154 |
| Inference (55) | 41 | 32 | 13 | 4 | 0.049 |
| Comparison (55) | 17 | 16 | 8 | 7 | 1.000 |
| Temporal (37) | 11 | 12 | 3 | 4 | 1.000 |
| Null (21) | 21 | 20 | 1 | 0 | 1.000 |

**No claim.** Graph answered 90 correctly against 80 for vector, and that difference is not statistically significant. We do not claim Throughline beats vector RAG. The inference slice is nominally ahead (p=0.049) but it is one of four slices tested without correction. On temporal questions the graph loses by one question. Both systems abstain on about half of all questions (51.8% and 54.4%), so the null score of 100% comes with many abstains on answerable questions. MultiHop-RAG has no official train and test split: the sample is a seeded draw from the single set, tuning used only a separate 30-question draw, and the full set of 2,556 questions was not run.

Cost and speed (same file): graph 6,477 tokens in and 54 out per question, vector 3,589 in and 23 out, both $0.00; wall time p50 / p95 11.86 s / 35.09 s for graph and 4.11 s / 24.63 s for vector.

**Benchmark harness.** The [`benchmark/`](benchmark/) folder is the reproduction entry point: its README, wrappers for replay, the 200-question sample and the full set, copies of the results and a stdlib `check_results.py`. The harness code stays in `src/throughline/eval/`.

### Reproduce

Re-derive the report from the committed rows (no model, no network):

```
PYTHONPATH=src python -m throughline.eval.report --mode sample
python scripts/check_results.py
```

Replay the answers from the committed cache with every provider call blocked (`make eval-replay`, which runs `scripts/verify_replay.sh`). A stranger needs:

1. `pip install -e ".[dev,graph,fetch,nlp,eval]"` and `python scripts/fetch_multihop.py` (the dataset, pinned by sha256).
2. Vector baseline: `make eval-index` (about 7 minutes, 0 LLM calls), then `python scripts/verify_replay.py --systems vector`.
3. Graph pipeline: a running HydraDB holding the corpus (`bash scripts/hydradb_start.sh`, then `make ingest`), then `python scripts/verify_replay.py --systems graph`. A SQLite store is not enough: it retrieves different passages and about half of the graph prompts miss the cache.

`make eval` runs the 200-question sample for both systems from the committed cache and would run only the 32 missing questions on a fresh quota day. `make eval-fresh` bypasses the cache and needs live quota on the pinned model. On a clean clone of the benchmark branch, the vector replay of 169 rows and the graph replay of 168 rows each made 0 provider calls and had 0 mismatches. Not yet verified: replaying against a HydraDB freshly built by `make ingest` (the check used the original one).

## Quickstart

You need Python 3.11, Docker (for HydraDB), and a free Gemini API key from Google AI Studio (only needed for live questions and new sources; the built-in workspace and the benchmark replay without it).

```
python -m venv .venv
. .venv/bin/activate                  # Windows: .venv\Scripts\activate
pip install -e ".[dev,graph,fetch,nlp,eval]"
python -m spacy download en_core_web_sm
cp .env.example .env                  # then set GEMINI_API_KEY in .env (never commit it)
python scripts/fetch_multihop.py      # downloads the dataset into data/raw/
bash scripts/hydradb_start.sh         # local HydraDB in Docker
make ingest                           # builds the built-in graph from the committed cache: 0 provider calls
make app                              # uvicorn on http://127.0.0.1:8000
```

Open http://127.0.0.1:8000 in a browser. Besides the read-only built-in news workspace there are two writable ones: **My workspace** and an empty **Demo workspace** (namespace `user_demo`) used for recording the demo; point `THROUGHLINE_DB_PATH` at a new file for a clean start. `make ingest` replays the committed extraction replies in `cache/eval/`; it takes a while because spaCy runs on every article, and it makes no provider call. Tests and lint: `make test`, `make lint`.

## How it works

```
 URLs / pasted text                         your question
        |                                         |
  fetch + extract text + find date          retrieve from graph  --> passages + dated relations
        |                                         |
  1 LLM call per article                    1 LLM call, numbered sources
  (relations, with a quote each)                  |
        |                                  citation check (retry once)
  check quotes in code, drop bad ones             |
        |                                   answer + path + sources
  write to HydraDB through SelfGraph              |
  (facts stamped with dates, newer         watch: re-ask when new articles arrive,
   facts supersede older ones)              compare the verdict with the last one
```

Plain English: each article becomes passages plus short facts such as "A is CEO of B" with the quote that supports it and a date. Facts are versioned, so a newer fact supersedes an older one but the old one stays in the history. A question retrieves passages and facts, the model answers from numbered sources only, and a word-level check refuses an answer whose citations do not match. A watched question stores its answer; after new articles arrive it is asked again, and a different verdict is shown as a change with the article behind it.

**Why a versioned graph helps here.** A vector index returns passages that look alike, with no notion of which report is newer or whether a fact was replaced. A graph with dated facts can answer "as of this date" and can show that an answer changed and why. In our benchmark that did not translate into a significant overall win, and on temporal questions it did not help at all, so this is a design reason, not a result.

## Where the code lives

| Path | What is there |
| --- | --- |
| `src/throughline/llm/` | the one LLM client: disk cache, token bucket, call ledger |
| `src/throughline/ingest/` | fetch, text and date extraction, extractor, built-in ingest, jobs and quota |
| `src/throughline/graph/` | SelfGraph store factory, schema, article writer |
| `src/throughline/answer/` | ask pipeline, citation check, verdicts, path |
| `src/throughline/watch/`, `brief/` | watched questions, evidence brief |
| `src/throughline/eval/` | sample, scorer, runner, report, vector baseline |
| `src/throughline/api/` | FastAPI app and routes; `web/` is the page it serves |
| `cache/eval/`, `data/results/` | committed model replies and benchmark results |
| `docs/` | PRD, spec, requirements, decisions, limits, results |

## Limitations

The full ledger, with what was measured, what was fixed and what was not, is in [docs/limits.md](docs/limits.md). Headlines: the benchmark is partial; extraction precision on 30 hand-judged relations is 50% strict and 83% lenient; the fixes for it apply only to newly added sources; 15 of 20 test URLs could be fetched; both systems abstain about half the time.

## More documents

- [docs/writeup.md](docs/writeup.md): submission write-up and go-to-market plan
- [docs/x-article.md](docs/x-article.md): draft article
- [docs/prd.md](docs/prd.md), [docs/SPEC.md](docs/SPEC.md), [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md), [docs/ROADMAP.md](docs/ROADMAP.md), [docs/DECISIONS.md](docs/DECISIONS.md), [docs/api.md](docs/api.md), [AGENTS.md](AGENTS.md)

## License and data

Code: Apache-2.0 ([LICENSE](LICENSE)). The built-in workspace uses the MultiHop-RAG dataset by Yixuan Tang and Yi Yang (arXiv:2401.15391), under the Open Data Commons Attribution License (ODC-By) v1.0. The articles remain the copyright of their publishers. Details in [NOTICE](NOTICE).
