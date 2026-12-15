#!/usr/bin/env bash
# Level B: the 200-question seeded sample. Answers already in cache/eval/ replay with 0 calls; only the
# unfinished 32 questions need live quota on the pinned model (gemini-3.1-flash-lite, 500 requests a day).
# Needs GEMINI_API_KEY in .env or the environment, and a running HydraDB for the graph system.
set -euo pipefail
cd "$(dirname "$0")/.."
make eval
python scripts/check_results.py
