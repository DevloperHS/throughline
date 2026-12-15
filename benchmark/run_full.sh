#!/usr/bin/env bash
# Level C: all 2,556 questions, both systems. About 5,112 calls: roughly 10 days of the free quota
# (500 requests a day). Rerun the same command each quota day; finished questions replay from the cache.
set -euo pipefail
cd "$(dirname "$0")/.."
make eval-full
