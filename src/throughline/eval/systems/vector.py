"""Vector RAG baseline (issue #31, E-03, D-073).

Same article texts, same chunker settings as the graph passages (SelfGraph ``chunk_text``,
512 tokens, 64 overlap), embedded with ``BAAI/bge-small-en-v1.5`` via fastembed on CPU. The top
chunks by cosine similarity become the evidence; they are numbered, headed and rendered by the
SAME code the graph pipeline uses (``answer.prompt.build_prompt``, template ``answer.v1``), trimmed
to the SAME prompt budget (``context_budget_tokens``, 4,000 estimated tokens, D-049) with the same
token estimator, and sent through the same ``complete()`` call (pinned model, temperature, max
tokens from ``config/answer.toml``). Only retrieval differs. Differences kept on purpose and
documented in D-073: no citation check or retry (that needs a graph), one call per question.

Index: ``vectors.npy`` (float32, L2-normalised) plus ``chunks.json`` and ``meta.json`` under
``.cache/vector_index/``. Build once (resumable, 0 LLM calls)::

    python -m throughline.eval.systems.vector build
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from throughline.answer.config import AnswerConfig, load_answer_config
from throughline.answer.pipeline import _clean_answer, _Item, trim_to_budget
from throughline.answer.prompt import EvidenceLine, build_prompt
from throughline.answer.verdict import is_abstain_text
from throughline.eval.config import EvalConfig, load_eval_config
from throughline.eval.types import STATE_ABSTAIN, STATE_ANSWERED, STATE_ERROR, SystemAnswer
from throughline.ingest.corpus import Article, load_corpus, sha256_file
from throughline.llm.types import LLMError

BATCH = 64


class Embedder(Protocol):
    """Anything that embeds passages and queries into L2-normalised vectors."""

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


@dataclass(frozen=True)
class ChunkRecord:
    url: str
    index: int
    text: str


def normalise(matrix: np.ndarray) -> np.ndarray:
    m = np.asarray(matrix, dtype=np.float32)
    if m.ndim == 1:
        m = m[None, :]
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


class FastEmbedder:
    """bge-small via fastembed (CPU). The model loads on first use."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        self.model_name = model_name
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from fastembed import TextEmbedding  # optional extra: pip install .[eval]

            self._model = TextEmbedding(model_name=self.model_name)
        return self._model

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        return normalise(np.array(list(self._load().embed(list(texts), batch_size=BATCH))))

    def embed_query(self, text: str) -> np.ndarray:
        return normalise(np.array(list(self._load().query_embed([text]))))[0]


# --- chunking ----------------------------------------------------------------------------
def chunk_articles(
    articles: Sequence[Article], chunk_tokens: int = 512, overlap_tokens: int | None = 64
) -> list[ChunkRecord]:
    """The graph's passages: ``chunk_text(article.body)`` per article, in corpus order."""
    from selfgraph.extraction import chunk_text  # same chunker SelfGraph's insert.text uses

    out: list[ChunkRecord] = []
    for article in articles:
        for c in chunk_text(article.body, max_tokens=chunk_tokens, overlap_tokens=overlap_tokens):
            out.append(ChunkRecord(article.url, c.index, c.text))
    return out


def chunks_digest(chunks: Sequence[ChunkRecord]) -> str:
    h = hashlib.sha256()
    for c in chunks:
        h.update(f"{c.url}\x1f{c.index}\x1f{c.text}\x1e".encode())
    return h.hexdigest()


# --- index -------------------------------------------------------------------------------
class VectorIndex:
    def __init__(self, vectors: np.ndarray, chunks: Sequence[ChunkRecord], meta: dict[str, Any]):
        if len(chunks) != len(vectors):
            raise ValueError("vectors and chunks differ in length")
        self.vectors = normalise(vectors) if len(vectors) else np.zeros((0, 1), np.float32)
        self.chunks = list(chunks)
        self.meta = meta

    def __len__(self) -> int:
        return len(self.chunks)

    def search(self, query: np.ndarray, k: int) -> list[tuple[ChunkRecord, float]]:
        """Top ``k`` chunks by cosine similarity; ties go to the earlier chunk."""
        if not len(self) or k <= 0:
            return []
        scores = self.vectors @ normalise(query)[0]
        order = sorted(range(len(scores)), key=lambda i: (-float(scores[i]), i))[:k]
        return [(self.chunks[i], float(scores[i])) for i in order]

    @classmethod
    def load(cls, index_dir: Path | str) -> VectorIndex:
        d = Path(index_dir)
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        rows = json.loads((d / "chunks.json").read_text(encoding="utf-8"))
        chunks = [ChunkRecord(r["url"], r["index"], r["text"]) for r in rows]
        return cls(np.load(d / "vectors.npy"), chunks, meta)


def build_index(
    articles: Sequence[Article],
    embedder: Embedder,
    index_dir: Path | str,
    *,
    chunk_tokens: int = 512,
    overlap_tokens: int | None = 64,
    model_name: str = "",
    corpus_sha256: str = "",
    batch: int = 128,
    progress: Any = None,
) -> VectorIndex:
    """Chunk, embed and save the index. Resumable: finished batches live in ``parts/``.

    A part is reused only when the digest of the chunk list matches the one it was built from, so
    changing the corpus or the chunker starts over instead of mixing vectors.
    """
    d = Path(index_dir)
    parts = d / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    chunks = chunk_articles(articles, chunk_tokens, overlap_tokens)
    digest = chunks_digest(chunks)
    marker = parts / "digest.txt"
    if not marker.exists() or marker.read_text(encoding="utf-8") != f"{digest}:{batch}":
        for old in parts.glob("part_*.npy"):
            old.unlink()
        marker.write_text(f"{digest}:{batch}", encoding="utf-8")
    total = len(chunks)
    started = time.perf_counter()
    done_new = 0
    for n, lo in enumerate(range(0, total, batch)):
        part = parts / f"part_{n:05d}.npy"
        if part.exists():
            continue
        texts = [c.text for c in chunks[lo : lo + batch]]
        vecs = normalise(embedder.embed_passages(texts))
        tmp = part.with_name(part.name + ".tmp")
        with tmp.open("wb") as fh:
            np.save(fh, vecs)
        tmp.replace(part)
        done_new += len(texts)
        if progress:
            rate = done_new / max(time.perf_counter() - started, 1e-9)
            progress(min(lo + batch, total), total, rate)
    arrays = [np.load(parts / f"part_{n:05d}.npy") for n in range((total + batch - 1) // batch)]
    vectors = np.concatenate(arrays) if arrays else np.zeros((0, 1), np.float32)
    meta = {
        "model": model_name,
        "chunk_tokens": chunk_tokens,
        "overlap_tokens": overlap_tokens,
        "chunks": total,
        "articles": len(articles),
        "dim": int(vectors.shape[1]) if len(vectors) else 0,
        "chunks_sha256": digest,
        "corpus_sha256": corpus_sha256,
        "build_seconds_this_run": round(time.perf_counter() - started, 1),
    }
    with (d / "vectors.npy.tmp").open("wb") as fh:
        np.save(fh, vectors)
    (d / "vectors.npy.tmp").replace(d / "vectors.npy")
    (d / "chunks.json").write_text(
        json.dumps([{"url": c.url, "index": c.index, "text": c.text} for c in chunks]),
        encoding="utf-8",
    )
    (d / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
    return VectorIndex(vectors, chunks, meta)


# --- evidence ----------------------------------------------------------------------------
def make_items(hits: Sequence[tuple[ChunkRecord, float]], catalog: Any) -> list[_Item]:
    """Ranked chunks as the pipeline's evidence items, numbered 1..n in rank order."""
    items = []
    for n, (chunk, _score) in enumerate(hits, start=1):
        items.append(
            _Item(
                n=n,
                kind="passage",
                id=f"{chunk.url}#{chunk.index}",
                text=chunk.text,
                url=chunk.url,
                urls=(chunk.url,),
                how="source_ids",
                meta=catalog.lookup(chunk.url),
                evidence=None,
            )
        )
    return items


def select_evidence(
    index: VectorIndex, query: np.ndarray, catalog: Any, k: int, budget: int
) -> list[_Item]:
    """Top-k chunks, then the graph pipeline's own budget trim (same token estimate)."""
    return trim_to_budget(make_items(index.search(query, k), catalog), budget)


def evidence_lines(items: Sequence[_Item]) -> list[EvidenceLine]:
    return [EvidenceLine(i.n, i.header, i.text) for i in items]


class VectorSystem:
    name = "vector"

    def __init__(
        self,
        index: VectorIndex,
        embedder: Embedder,
        catalog: Any,
        client: Any,
        *,
        purpose: str = "eval",
        config: AnswerConfig | None = None,
        k: int = 7,
    ) -> None:
        self.index = index
        self.embedder = embedder
        self.catalog = catalog
        self.client = client
        self.purpose = purpose
        self.config = config or load_answer_config()
        self.k = k

    async def answer(self, question: str) -> SystemAnswer:
        cfg = self.config
        started = time.perf_counter()
        out = SystemAnswer(prompt_version=cfg.prompt_version)
        try:
            query = await asyncio.to_thread(self.embedder.embed_query, question)
            items = select_evidence(
                self.index, query, self.catalog, self.k, cfg.context_budget_tokens
            )
            out.evidence_urls = sorted({u for i in items for u in i.urls})
            out.extra = {"shown": len(items), "est_tokens": sum(_est(i) for i in items)}
            if not items:
                out.state, out.abstained = STATE_ABSTAIN, True
                return out
            prompt = build_prompt(cfg.prompt_version, question, evidence_lines(items))
            res = await asyncio.to_thread(
                self.client.complete,
                prompt,
                purpose=self.purpose,
                model=None,
                max_tokens=cfg.max_output_tokens,
                temperature=cfg.temperature,
                role=cfg.role,
                cache_scope=None,
            )
            out.tokens_in, out.tokens_out, out.calls = res.tokens_in, res.tokens_out, res.calls
            out.seconds_llm = 0.0 if res.cache_hit else round(res.seconds, 3)
            out.cache_hit, out.model = res.cache_hit, res.model
            text = _clean_answer(res.text)
            if is_abstain_text(text):
                out.state, out.abstained = STATE_ABSTAIN, True
            else:
                out.state, out.text = STATE_ANSWERED, text
        except LLMError as exc:
            out.state, out.error = STATE_ERROR, f"{type(exc).__name__}: {str(exc)[:200]}"
        finally:
            out.seconds_wall = round(time.perf_counter() - started, 3)
        return out


def _est(item: _Item) -> int:
    from throughline.answer.pipeline import estimate_tokens

    return estimate_tokens(item)


# --- CLI ---------------------------------------------------------------------------------
def _progress(done: int, total: int, rate: float) -> None:
    eta = (total - done) / rate if rate else 0
    print(f"  embedded {done}/{total} chunks  ({rate:.0f}/s, about {eta:.0f}s left)", flush=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m throughline.eval.systems.vector")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="chunk and embed the built-in corpus (0 LLM calls)")
    b.add_argument("--limit-articles", type=int, help="only the first N articles (testing)")
    b.add_argument("--batch", type=int, default=128)
    sub.add_parser("info", help="print the saved index metadata")
    args = p.parse_args(argv)
    cfg: EvalConfig = load_eval_config()
    index_dir = cfg.path(cfg.index_dir)
    if args.cmd == "info":
        meta = index_dir / "meta.json"
        print(meta.read_text(encoding="utf-8") if meta.exists() else "no index built")
        return 0
    corpus = cfg.path("data/raw/corpus.json")
    articles = load_corpus(corpus)
    if args.limit_articles:
        articles = articles[: args.limit_articles]
    t0 = time.perf_counter()
    print(f"chunking {len(articles)} articles, embedding with {cfg.embed_model} ...", flush=True)
    index = build_index(
        articles,
        FastEmbedder(cfg.embed_model),
        index_dir,
        chunk_tokens=cfg.chunk_tokens,
        overlap_tokens=cfg.overlap_tokens,
        model_name=cfg.embed_model,
        corpus_sha256=sha256_file(corpus),
        batch=args.batch,
        progress=_progress,
    )
    print(
        f"index: {len(index)} chunks from {len(articles)} articles in "
        f"{time.perf_counter() - t0:.0f}s -> {index_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
