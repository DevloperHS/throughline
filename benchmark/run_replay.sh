#!/usr/bin/env bash
# Level A: verify only. Replays the committed answers with every provider call blocked (0 model calls).
# Runs `make eval-replay` (bash scripts/verify_replay.sh). Needs the dataset, the `eval` extra and,
# for the graph part, a HydraDB holding the corpus. SKIP_GRAPH=1 checks the vector baseline only.
set -euo pipefail
cd "$(dirname "$0")/.."
make eval-replay
python benchmark/check_results.py
