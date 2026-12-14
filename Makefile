.PHONY: setup lint fmt test app ingest eval eval-full eval-fresh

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

eval:
	@echo "not implemented yet: see issue #30"; exit 1

eval-full:
	@echo "not implemented yet: see issue #33"; exit 1

eval-fresh:
	@echo "not implemented yet: see issue #30"; exit 1
