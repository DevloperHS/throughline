"""Built-in replay guard (D-140): rules v2 over the committed cache must keep 1,908 relations.

This is what keeps the benchmark graph reproducible while v3 evolves. It reads only `cache/eval/`
through a client that raises on a miss (no provider call), and it needs the 609-article corpus
(`data/raw/corpus.json`, not committed), the spaCy model and the committed cache. The full replay
takes several minutes because spaCy runs on every article, so it runs only with
`THROUGHLINE_REPLAY=1`; a 60-article prefix runs whenever the resources exist.
"""

from __future__ import annotations

import os

import pytest

from throughline.ingest.builtin import CORPUS_PATH, ROOT
from throughline.ingest.candidates import CandidatesUnavailable, find_candidates
from throughline.ingest.corpus import load_corpus
from throughline.ingest.replay import CacheOnlyClient, builtin_cache_files, replay_builtin

KEPT_FULL = 1908  # data/results/ingest_builtin_summary.json, relations.kept
KEPT_PREFIX_60 = 182  # measured with the v2 code of origin/main


def _need_resources() -> None:
    if builtin_cache_files(ROOT) < 200:
        pytest.skip("cache/eval has fewer than 200 files (committed cache not present)")
    if not CORPUS_PATH.exists():
        pytest.skip("data/raw/corpus.json is not present (python scripts/fetch_multihop.py)")
    try:
        find_candidates("Acme Corp bought Beta Inc.")
    except CandidatesUnavailable:
        pytest.skip("spaCy model en_core_web_sm is not installed")


def test_v2_replay_prefix_is_all_cache_hits_and_stable() -> None:
    _need_resources()
    arts = load_corpus(CORPUS_PATH)[:60]
    client = CacheOnlyClient()
    out = replay_builtin(arts, client, "v2")
    assert client.misses == 0 and client.hits >= 20
    assert not any(e.failed for e in out)
    assert sum(len(e.relations) for e in out) == KEPT_PREFIX_60
    assert all(e.rule_hits == {} and e.rules_version == "v2" for e in out)


@pytest.mark.skipif(os.environ.get("THROUGHLINE_REPLAY") != "1", reason="set THROUGHLINE_REPLAY=1")
def test_v2_replay_keeps_1908_relations() -> None:
    _need_resources()
    arts = load_corpus(CORPUS_PATH)
    assert len(arts) == 609
    client = CacheOnlyClient()
    out = replay_builtin(arts, client, "v2")
    assert client.misses == 0
    assert not any(e.failed for e in out)
    assert sum(len(e.relations) for e in out) == KEPT_FULL
