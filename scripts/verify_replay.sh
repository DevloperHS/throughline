#!/usr/bin/env bash
# Clean-checkout replay check (#34, E-05): re-answer the committed benchmark from cache/eval/ with
# every provider call blocked, then compare answers, tokens and scores with data/results/.
#
#   bash scripts/verify_replay.sh            # vector baseline, then graph on a running HydraDB
#   SKIP_GRAPH=1 bash scripts/verify_replay.sh   # vector only (no HydraDB needed)
#
# Needs: data/raw/ (python scripts/fetch_multihop.py), the `eval` extra, and for the graph part a
# HydraDB with the built-in corpus (`bash scripts/hydradb_start.sh`, then `make ingest`, which
# replays the committed extraction cache with 0 provider calls). A SQLite store is NOT enough for
# the graph part: its retrieval differs from HydraDB's, so about half the prompts miss the cache
# (D-134). Exit code 0 only when every part reports 0 provider calls and 0 mismatches.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="${PYTHONPATH:-src}"
PY="${PYTHON:-python}"

if [ ! -f .cache/vector_index/meta.json ]; then
  echo "building the vector index (about 7 minutes, 0 LLM calls)"
  "$PY" -m throughline.eval.systems.vector build
fi
"$PY" scripts/verify_replay.py --systems vector
if [ "${SKIP_GRAPH:-0}" != "1" ]; then
  "$PY" scripts/verify_replay.py --systems graph --backend hydradb --concurrency 2
fi
"$PY" scripts/check_results.py
