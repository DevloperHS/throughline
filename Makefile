.PHONY: setup lint fmt test app ingest eval eval-full eval-fresh eval-dev eval-index eval-replay

setup:
	python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev,nlp,eval]"

lint:
	ruff check . && ruff format --check .

fmt:
	ruff check --fix . && ruff format .

test:
	pytest -q

app:
	uvicorn throughline.api.app:app --host 127.0.0.1 --port 8000

ingest:
	python -m throughline.ingest.builtin --backend hydradb $(INGEST_ARGS)

EVAL_ARGS ?=

# Vector index for the baseline: built once, 0 LLM calls, resumable (needs the `eval` extra).
eval-index:
	python -m throughline.eval.systems.vector build

# 200-question seeded sample, both systems. Replays from the committed cache cache/eval/.
eval:
	python -m throughline.eval.runner --mode sample --systems graph,vector $(EVAL_ARGS)

# All 2,556 questions (best effort over several quota days).
eval-full:
	python -m throughline.eval.runner --mode full --systems graph,vector $(EVAL_ARGS)

# Bypass the cache: real calls, needs live quota on the pinned model.
eval-fresh:
	python -m throughline.eval.runner --mode sample --systems graph,vector --fresh $(EVAL_ARGS)

# The 30-question dev draw (the only data used for tuning).
eval-dev:
	python -m throughline.eval.runner --mode dev --systems graph,vector $(EVAL_ARGS)

# Clean-checkout replay check (#34): re-answer the committed results from cache/eval/ with every
# provider call blocked. Vector part needs `make eval-index`; graph part needs a HydraDB with the corpus.
eval-replay:
	bash scripts/verify_replay.sh
