<div align="center">

# Throughline

**Ask questions of your own news sources, and get told when a new article changes the answer.**

Every answer has numbered citations and a path through a versioned graph of dated facts.<br>
Watch a question, and Throughline shows the old answer, the new one and the article that caused the change.

<br>

![Python](https://img.shields.io/badge/Python_3.11-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white)
![HydraDB](https://img.shields.io/badge/HydraDB_0.5.0-1F2937?style=flat-square)
![SelfGraph](https://img.shields.io/badge/SelfGraph-4B5563?style=flat-square)
![Gemini](https://img.shields.io/badge/Gemini_API-8E75B2?style=flat-square&logo=googlegemini&logoColor=white)
<br>
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)
![Render](https://img.shields.io/badge/Render-46E3B7?style=flat-square&logo=render&logoColor=black)
![pytest](https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white)
![ruff](https://img.shields.io/badge/ruff-D7FF64?style=flat-square&logo=ruff&logoColor=black)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-D22128?style=flat-square)](LICENSE)
![Status: Hackathon submission](https://img.shields.io/badge/Status-Hackathon_submission-F59E0B?style=flat-square)
[![CI](https://github.com/DevloperHS/throughline/actions/workflows/ci.yml/badge.svg)](https://github.com/DevloperHS/throughline/actions/workflows/ci.yml)

[**Features**](#features) · [**How it works**](#how-it-works) · [**HydraDB**](#how-hydradb-is-used) · [**Live demo**](#live-demo) · [**Benchmark**](#benchmark) · [**Getting started**](#getting-started) · [**Project structure**](#project-structure)

<br>

<img src="docs/img/desktop-answer.png" alt="A Throughline answer card with a verdict, numbered citations and the path through the graph" width="100%">

</div>

<br>

> [!IMPORTANT]
> **Throughline is a hackathon submission built on free tiers only.** Known limits today:
> - The **live site uses SelfGraph on SQLite**, because free hosts cannot run the HydraDB container. The benchmark and the demo ran on HydraDB 0.5.0.
> - The benchmark is **partial: 168 of 200 questions finished**. The lead over vector search (90 right against 80) is **not statistically significant** (exact McNemar p about 0.15). We make no claim that it beats plain search.
> - The live site runs on Gemini free-tier limits and a free Render service, so expect a **cold start** (about a minute) after idle time and occasional rate-limit messages.
> - Hosted workspaces are **private to a browser session** and are **deleted after 24 hours idle**.
>
> The full ledger is in [docs/limits.md](docs/limits.md).

<a id="features"></a>

## ✨ Features

| Feature | What you get |
|:---|:---|
| 💬 **Ask with citations** | An answer, the chain of connections behind it and numbered sources with the supporting passage. A word-level check refuses an answer whose citations do not match. |
| 🙅 **Abstain** | When the sources do not say, you get "Insufficient information in these sources" instead of a guess. |
| 👁️ **Watch and Refresh** | Mark a question as watched. When new articles arrive, Refresh re-asks it and shows old against new, plus the article that caused the change. |
| 🕰️ **As-of date slider** | Answer using only articles published on or before a date. |
| 📄 **Evidence brief** | Export any answer, or a watchlist, as a dated Markdown brief (with a print view). |
| 🔗 **Add your own links** | Paste URLs or text. Each article shows its cost in model calls and a per-URL status with failure reasons, Retry and an editable date. |
| 📊 **Benchmark tab** | The graph pipeline against a vector-RAG baseline, with the real numbers and caveats. |
| 💸 **$0 free tier** | No card. The app shows $0.00 spent on every answer. |

> [!NOTE]
> The built-in workspace is a read-only copy of 609 news articles (Sept to Dec 2023) from the MultiHop-RAG dataset. With no key, the four example questions replay stored answers. Paste your own free Gemini key to ask new questions and add sources.

<a id="how-it-works"></a>

## ⚙️ How it works

```mermaid
flowchart LR
    A["🔗 Add sources<br/>URLs or pasted text"] --> B["🧾 Extract<br/>1 model call per article<br/>dated facts + quotes"]
    B --> C["🗄️ Graph<br/>HydraDB via SelfGraph<br/>passages + dated relations"]
    C --> D["💬 Ask<br/>numbered evidence<br/>cited answer"]
    D --> E["👁️ Watch<br/>re-ask on new articles<br/>flag a changed answer"]
```

1. **Add sources:** Throughline fetches each page, extracts the text and finds the publication date.
2. **Extract:** one model call per article returns short facts such as "A is CEO of B", each with a supporting quote and a date. Code checks every quote against the article and drops bad ones. The facts go into HydraDB through SelfGraph, and a newer fact supersedes an older one while the old one stays in the history.
3. **Ask and watch:** a question retrieves passages and facts, the model answers from numbered sources only, and the citations are checked. A watched question stores its verdict; after new articles arrive it is asked again, and a different verdict is shown as a change with the article behind it.

<a id="how-hydradb-is-used"></a>

## 🧠 How HydraDB is used

Throughline writes and reads everything through [SelfGraph](https://github.com/hydra-db/selfgraph) (pinned by commit in `pyproject.toml`):

- **`insert.text` passages:** each article goes in as passages, so every fact has text to quote.
- **Dated relations with event time:** extracted facts are attached to the passage with the date they became true.
- **`retrieve` with `as_of` and `known_at`:** `as_of` powers the as-of slider and `known_at` shows what the graph held at a given moment, so a later article never leaks into an earlier answer.
- **Numbered evidence:** retrieval returns evidence the prompt cites as [1], [2] and so on.
- **`check_citations`:** the answer's citations are verified before it is shown.

Behaviour we verified by execution, including the quirks we worked around, is in [docs/selfgraph-notes.md](docs/selfgraph-notes.md).

**What runs where.** The benchmark graph answers and the recorded demo ran on **HydraDB 0.5.0** in Docker. The **live site and the Docker image run the same SelfGraph code on its SQLite store**, because free hosts cannot run HydraDB. App state (workspaces, history, watches) is always in SQLite. The two stores retrieve different passages, so SQLite answers are not identical to the benchmark's.

<a id="live-demo"></a>

## 🌐 Live demo

**https://throughline-ujsj.onrender.com** (free Render service: the first load after idle can take about a minute)

Demo video: [add link]

A step-by-step script for the live site is in [docs/live-demo-script.md](docs/live-demo-script.md). What visitors see: [docs/hosted-demo.md](docs/hosted-demo.md).

<a id="benchmark"></a>

## 📊 Benchmark

The graph pipeline against a plain vector-RAG baseline on [MultiHop-RAG](https://huggingface.co/datasets/yixuantt/MultiHopRAG), one pinned model (`gemini-3.1-flash-lite`), same prompt and settings. Only retrieval differs. From [docs/results.md](docs/results.md):

| Slice (paired) | n | Graph correct | Vector correct | Graph only | Vector only | McNemar p |
|:---|---:|---:|---:|---:|---:|---:|
| Overall | 168 | 90 | 80 | 25 | 15 | 0.154 |
| Inference | 55 | 41 | 32 | 13 | 4 | 0.049 |
| Comparison | 55 | 17 | 16 | 8 | 7 | 1.000 |
| Temporal | 37 | 11 | 12 | 3 | 4 | 1.000 |
| Null | 21 | 21 | 20 | 1 | 0 | 1.000 |

- **Claim:** on the 168 questions both systems finished, graph answered 90 correctly and vector 80, and every number re-derives from the committed rows and answer cache.
- **Non-claim:** that gap is not statistically significant, and the sample is 200 of 2,556 questions with 32 left unfinished when the daily quota ran out. The inference slice (p=0.049) is one of four tested without correction. On temporal questions the graph loses by one. Both systems abstain on about half of all questions.

Reproduce and verify: [benchmark/README.md](benchmark/README.md). One command replays the committed answers with every provider call blocked:

```bash
make eval-replay       # needs the dataset, the eval extra and, for the graph part, HydraDB with the corpus
python benchmark/check_results.py   # checks the committed result files, no model, no network
```

<a id="getting-started"></a>

## 🚀 Getting started

**Requirements:** Python 3.11, and a free [Gemini API key](https://aistudio.google.com/) for live questions and new sources. Docker is needed only for HydraDB. The built-in workspace and the benchmark replay work without a key.

```bash
git clone https://github.com/DevloperHS/throughline.git
cd throughline
python -m venv .venv
. .venv/bin/activate                    # Windows: .venv\Scripts\activate
pip install -e ".[dev,graph,fetch,nlp,eval]"
python -m spacy download en_core_web_sm
cp .env.example .env                    # set GEMINI_API_KEY in .env, never commit it
python scripts/fetch_multihop.py        # downloads the dataset into data/raw/ (sha256 pinned)
```

Run on SQLite (no Docker), then open http://127.0.0.1:8000:

```bash
python -m throughline.ingest.builtin --backend sqlite   # builds the built-in graph from the committed cache, 0 model calls
make app
```

<details>
<summary><b>Run on HydraDB, tests, Docker and environment variables</b></summary>

<br>

**HydraDB in Docker** (what the benchmark used):

```bash
bash scripts/hydradb_start.sh           # local HydraDB 0.5.0 container
# set THROUGHLINE_GRAPH_BACKEND=hydradb in .env
make ingest                             # builds the built-in graph on HydraDB from the committed cache: 0 provider calls
make app
```

`make ingest` replays the committed extraction replies in `cache/eval/`. It takes a while because spaCy runs on every article, and it makes no provider call.

**Tests and lint:**

```bash
make test        # pytest -q
make lint        # ruff check and ruff format --check
make fmt         # auto-fix
```

**The hosted image locally:**

```bash
docker build -t throughline .
docker run --rm -p 7860:7860 throughline      # no keys: the example questions replay
```

**Environment variables** (names only; see `.env.example`):

| Variable | Used for |
|:---|:---|
| `GEMINI_API_KEY` | Live questions and new sources. Without it the examples replay. |
| `THROUGHLINE_GRAPH_BACKEND` | `sqlite` (default) or `hydradb`. |
| `THROUGHLINE_GRAPH_SQLITE_PATH` | Where the SQLite graph file lives. |
| `HYDRADB_URL`, `HYDRADB_BOLT_URI`, `HYDRADB_TOKEN`, `HYDRADB_TOKEN_FILE` | Connecting to HydraDB. |
| `THROUGHLINE_DAILY_CALL_CAP` | A local cap on model calls per day. |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `OPENROUTER_API_KEY` | Optional alternative providers. |

</details>

<a id="deploy"></a>

## 🛰️ Deploy

The repo ships a `Dockerfile` and a Render Blueprint (`render.yaml`). The built-in graph is baked into the image from the committed cache at build time, so a cold start takes seconds. Steps, costs and a security checklist: [docs/deploy.md](docs/deploy.md).

<a id="project-structure"></a>

## 🗂️ Project structure

```text
throughline/
├── src/throughline/
│   ├── llm/         # the one LLM client: disk cache, token bucket, call ledger
│   ├── ingest/      # fetch, text and date extraction, extractor, built-in ingest, jobs, quota
│   ├── graph/       # SelfGraph store factory, schema, article writer
│   ├── answer/      # ask pipeline, citation check, verdicts, path
│   ├── watch/       # watched questions, as-of
│   ├── brief/       # evidence brief export
│   ├── eval/        # sample, scorer, runner, report, vector baseline
│   ├── hosting/     # hosted-copy guards, keys, sessions
│   ├── api/         # FastAPI app and routes
│   └── db/          # app database schema and repository
├── web/             # the single static page the API serves
├── config/          # workspaces, providers, answer, ingest and eval settings
├── cache/           # committed model replies: eval replay and hosted demo answers
├── data/            # sample ids and benchmark results
├── benchmark/       # reproduction folder: README, replay and run scripts, result copies
├── scripts/         # dataset fetch, replay check, HydraDB start, Docker entrypoint, demo cache
├── tests/           # unit and integration tests
├── docs/            # results, limits, deploy, API, SelfGraph notes, demo and submission docs
├── Dockerfile
└── render.yaml
```

<a id="limits"></a>

## ⚠️ Limits

The honest list, with what was measured and what was fixed, is in [docs/limits.md](docs/limits.md). Headlines: the benchmark is partial, extraction precision on 30 hand-judged relations is 50% strict and 83% lenient, the fixes apply only to newly added sources, both systems abstain about half the time, and the graph answer path is about three times slower than vector search at the median.

<a id="submission"></a>

## 📝 Submission

Checklist of what the hackathon asks for and where each item is: [docs/submission-checklist.md](docs/submission-checklist.md). Write-up: [docs/writeup.md](docs/writeup.md). Walkthrough outline: [docs/walkthrough-outline.md](docs/walkthrough-outline.md).

<a id="license"></a>

## 📜 License and data

Code: Apache-2.0 ([LICENSE](LICENSE)).

The built-in workspace uses the MultiHop-RAG dataset by Yixuan Tang and Yi Yang ([arXiv:2401.15391](https://arxiv.org/abs/2401.15391)), under the Open Data Commons Attribution License (ODC-By) v1.0. The articles remain the copyright of their publishers. Details in [NOTICE](NOTICE).
