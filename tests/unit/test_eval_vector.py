"""Vector baseline: chunking parity, top-k, evidence formatting and budget parity (E-03)."""

from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path

import numpy as np
import pytest

from throughline.answer.catalog import InMemoryCatalog
from throughline.answer.config import load_answer_config
from throughline.answer.pipeline import estimate_tokens
from throughline.answer.prompt import build_prompt, prompt_id
from throughline.eval.config import load_eval_config
from throughline.eval.systems.vector import (
    ChunkRecord,
    VectorIndex,
    VectorSystem,
    build_index,
    chunk_articles,
    evidence_lines,
    make_items,
    normalise,
    select_evidence,
)
from throughline.ingest.corpus import load_corpus
from throughline.llm.types import Result

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "corpus_small.json"
DIM = 32


class FakeEmbedder:
    """Bag-of-words hashing embedder: texts that share words are close."""

    def __init__(self) -> None:
        self.passage_calls = 0

    @staticmethod
    def vec(text: str) -> np.ndarray:
        v = np.zeros(DIM, dtype=np.float32)
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
        return v

    def embed_passages(self, texts):
        self.passage_calls += 1
        return normalise(np.array([self.vec(t) for t in texts]))

    def embed_query(self, text):
        return normalise(self.vec(text))[0]


class FakeClient:
    def __init__(self, reply: str = "Acme, per the filing [1].") -> None:
        self.reply = reply
        self.calls: list[dict] = []

    def complete(self, prompt, **kw):
        self.calls.append({"prompt": prompt, **kw})
        return Result(self.reply, 1200, 9, 2.5, False, "pinned", "gemini")


def articles():
    return load_corpus(FIXTURE)


def test_chunking_matches_selfgraph_chunker_defaults():
    from selfgraph.extraction import chunk_text

    cfg = load_eval_config()
    assert (cfg.chunk_tokens, cfg.overlap_tokens) == (512, 64)
    arts = articles()
    got = chunk_articles(arts, cfg.chunk_tokens, cfg.overlap_tokens)
    want = [(a.url, c.index, c.text) for a in arts for c in chunk_text(a.body)]  # graph defaults
    assert [(c.url, c.index, c.text) for c in got] == want
    long_body = "word " * 2000
    assert len(chunk_text(long_body, max_tokens=512, overlap_tokens=64)) > 1


def test_index_build_is_resumable_and_search_ranks_by_cosine(tmp_path):
    arts = articles()
    emb = FakeEmbedder()
    idx = build_index(arts, emb, tmp_path, batch=4, model_name="fake")
    first_calls = emb.passage_calls
    assert len(idx) == len(chunk_articles(arts)) and idx.meta["model"] == "fake"
    emb2 = FakeEmbedder()
    again = build_index(arts, emb2, tmp_path, batch=4, model_name="fake")  # all parts reused
    assert emb2.passage_calls == 0 < first_calls
    assert np.allclose(idx.vectors, again.vectors)
    loaded = VectorIndex.load(tmp_path)
    assert [c.text for c in loaded.chunks] == [c.text for c in idx.chunks]
    hits = loaded.search(emb.embed_query(idx.chunks[5].text), k=3)
    assert hits[0][0] == idx.chunks[5] and hits[0][1] == pytest.approx(1.0, abs=1e-5)
    assert [s for _, s in hits] == sorted((s for _, s in hits), reverse=True)


def test_search_top_k_and_ties_go_to_the_earlier_chunk():
    chunks = [ChunkRecord(f"u{i}", 0, f"t{i}") for i in range(4)]
    vecs = np.array([[1, 0], [0, 1], [1, 0], [0.5, 0.5]], dtype=np.float32)
    idx = VectorIndex(vecs, chunks, {})
    got = [c.url for c, _ in idx.search(np.array([1.0, 0.0]), k=3)]
    assert got == ["u0", "u2", "u3"]
    assert idx.search(np.array([1.0, 0.0]), k=0) == []
    assert len(idx.search(np.array([1.0, 0.0]), k=99)) == 4


def test_evidence_uses_the_graph_numbering_header_and_prompt_template():
    arts = articles()
    catalog = InMemoryCatalog(arts)
    emb = FakeEmbedder()
    chunks = chunk_articles(arts)
    index = VectorIndex(emb.embed_passages([c.text for c in chunks]), chunks, {})
    items = select_evidence(index, emb.embed_query("Acme merger Globex"), catalog, k=3, budget=4000)
    assert [i.n for i in items] == [1, 2, 3]
    assert all(i.kind == "passage" and i.urls == (i.url,) for i in items)
    prompt = build_prompt("answer.v1", "Who spoke first?", evidence_lines(items))
    assert prompt.startswith(prompt_id("answer.v1"))
    first = items[0]
    assert f"[1] ({first.header})\n" in prompt
    assert first.header.startswith("Example Wire, 2023-")  # outlet, date, "title" like the graph
    assert "Question: Who spoke first?" in prompt and prompt.rstrip().endswith("Answer:")


def test_k_fits_the_graph_prompt_budget_with_full_size_chunks():
    cfg, answer = load_eval_config(), load_answer_config()
    assert answer.context_budget_tokens == 4000
    chunks = [ChunkRecord(f"https://x.test/{i}", 0, "w" * 2048) for i in range(12)]
    catalog = InMemoryCatalog()
    hits = [(c, 1.0 - i / 100) for i, c in enumerate(chunks)]
    items = make_items(hits, catalog)
    k_budget = 0
    for n in range(1, 13):
        if sum(estimate_tokens(i) for i in items[:n]) <= answer.context_budget_tokens:
            k_budget = n
    assert cfg.k == k_budget == 7  # the largest k whose chunks still fit the shared budget
    shown = select_evidence(
        VectorIndex(np.eye(12, dtype=np.float32), chunks, {}),
        np.ones(12, dtype=np.float32),
        catalog,
        k=12,
        budget=answer.context_budget_tokens,
    )
    assert len(shown) == 7 and sum(estimate_tokens(i) for i in shown) <= 4000


def test_system_answer_uses_the_same_call_settings_as_the_graph_pipeline():
    arts = articles()
    chunks = chunk_articles(arts)
    emb = FakeEmbedder()
    index = VectorIndex(emb.embed_passages([c.text for c in chunks]), chunks, {})
    client = FakeClient()
    cfg = load_answer_config()
    system = VectorSystem(index, emb, InMemoryCatalog(arts), client, config=cfg, k=3)
    ans = asyncio.run(system.answer("Who spoke first about the merger?"))
    call = client.calls[0]
    assert call["purpose"] == "eval" and call["model"] is None and call["role"] == cfg.role
    assert call["max_tokens"] == cfg.max_output_tokens and call["temperature"] == cfg.temperature
    assert ans.state == "answered" and ans.text == "Acme, per the filing [1]."
    assert (ans.tokens_in, ans.tokens_out, ans.calls, ans.cache_hit) == (1200, 9, 1, False)
    assert ans.seconds_llm == 2.5 and ans.model == "pinned" and ans.evidence_urls
    assert ans.prompt_version == cfg.prompt_version


def test_system_abstain_and_cached_reply():
    arts = articles()
    chunks = chunk_articles(arts)
    emb = FakeEmbedder()
    index = VectorIndex(emb.embed_passages([c.text for c in chunks]), chunks, {})
    client = FakeClient("Insufficient information.")
    system = VectorSystem(index, emb, InMemoryCatalog(arts), client, k=2)
    ans = asyncio.run(system.answer("anything"))
    assert ans.state == "abstain" and ans.abstained and ans.text == ""
