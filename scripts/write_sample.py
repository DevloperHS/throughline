"""Write the 20-article extraction sample to a fresh HydraDB namespace and read it back.

Usage: python scripts/write_sample.py [--backend hydradb|sqlite]

Needs `.cache/extract_sample.json` (made by `python scripts/extract_sample.py`, which calls the
LLM; this script does not) and `data/raw/corpus.json` (`python scripts/fetch_multihop.py`).
Writes into a new namespace `live_<uuid8>`, prints seconds per article, then runs sample
retrievals: context size, passages with source URLs, relation lines, numbered evidence, an
`as_of` read, `check_answerable` and `check_citations`. No LLM calls anywhere. HydraDB must be
running (`bash scripts/hydradb_start.sh`); the token is read from `.hydradb/auth-token` and is
never printed.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import uuid
from collections import Counter
from dataclasses import fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from throughline.graph import open_graph  # noqa: E402
from throughline.graph.store import GraphConfig  # noqa: E402
from throughline.graph.writer import WriteResult, write_articles  # noqa: E402
from throughline.ingest.analyse import (  # noqa: E402
    ArticleExtraction,
    ExtractedEntity,
    ExtractedRelation,
)
from throughline.ingest.corpus import load_corpus  # noqa: E402
from throughline.workspaces import Workspace, load_workspaces  # noqa: E402

SAMPLE = ROOT / ".cache" / "extract_sample.json"
CORPUS = ROOT / "data" / "raw" / "corpus.json"


def _build(cls, row: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in row.items() if k in names})


def load_extractions(path: Path) -> list[ArticleExtraction]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for row in data["articles"]:
        ext = _build(
            ArticleExtraction,
            {k: v for k, v in row.items() if k not in ("entities", "relations", "candidates")},
        )
        ext.entities = [_build(ExtractedEntity, e) for e in row.get("entities", [])]
        ext.relations = [_build(ExtractedRelation, r) for r in row.get("relations", [])]
        out.append(ext)
    return out


def short(url, n=58):
    return url if not url or len(url) <= n else "..." + url[-n:]


def show(res, *, max_chars=150, max_lines=14) -> None:
    ev = res.evidence or []
    kinds = Counter(e.kind for e in ev)
    print(f"  context: {len(res.context)} chars, reason={res.reason}, evidence={dict(kinds)}")
    shown = 0
    for e in ev:
        if e.kind == "entity":
            continue  # counted above; the lines are noise
        if shown >= max_lines:
            print("    ...")
            break
        text = " ".join(e.text.split())
        text = text if len(text) <= max_chars else text[:max_chars] + "..."
        print(
            f"    [{e.n}] {e.kind:<8} src={short(e.source_id)} n_srcs={len(e.source_ids)} | {text}"
        )
        shown += 1


async def main_async(args) -> int:
    if not SAMPLE.exists():
        print(
            f"missing {SAMPLE.relative_to(ROOT)}: regenerate with `python scripts/extract_sample.py` (calls the LLM)"
        )
        return 2
    if not CORPUS.exists():
        print(f"missing {CORPUS.relative_to(ROOT)}: run `python scripts/fetch_multihop.py`")
        return 2

    extractions = load_extractions(SAMPLE)
    by_url = {a.url: a for a in load_corpus(CORPUS)}
    items = [(by_url[e.url], e) for e in extractions if e.url in by_url]
    print(
        f"sample: {len(items)} articles, {sum(len(e.relations) for _, e in items)} relations, "
        f"{sum(e.failed for _, e in items)} failed extractions"
    )

    ns = f"live_{uuid.uuid4().hex[:8]}"
    ws = Workspace(id=ns, name="live sample", kind="user", read_only=False, namespace=ns)
    cfg = GraphConfig.from_env()
    if args.backend == "sqlite":
        cfg = GraphConfig(backend="sqlite", sqlite_path=str(Path(tempfile.mkdtemp()) / "g.sqlite"))
    print(f"backend={args.backend} namespace={ns}")

    async with open_graph(ns, backend=args.backend, config=cfg) as g:

        def progress(done, total, out):
            if isinstance(out, WriteResult):
                print(
                    f"  {done:>2}/{total} {out.seconds:6.2f}s {out.status:<9} ent={out.entities_written:<3} "
                    f"rel={out.relations_written:<2} chunks={out.chunks_written} {out.url[-60:]}"
                    + (f" warnings={out.warnings}" if out.warnings else "")
                )
            else:
                print(f"  {done:>2}/{total} ERROR {out.url}: {out.error}")

        summary = await write_articles(g, ws, items, progress=progress)
        secs = [r.seconds for r in summary.results]
        print(
            f"\nwrote {len(summary.results)} ok, {len(summary.errors)} errors in {summary.seconds:.1f}s total"
        )
        if secs:
            print(
                f"per article: mean {statistics.mean(secs):.2f}s, median {statistics.median(secs):.2f}s, "
                f"max {max(secs):.2f}s; entities={summary.entities_written} relations={summary.relations_written}"
            )
            print(f"extrapolated 609 articles: {609 * statistics.mean(secs) / 60:.1f} min at mean")

        again = await write_articles(g, ws, items)
        print(
            f"rewrite: unchanged={again.unchanged} created={again.created} updated={again.updated} "
            f"errors={len(again.errors)} in {again.seconds:.1f}s"
        )

        questions = [
            ("example", e.question) for e in load_workspaces()["builtin_multihop"].examples
        ]
        ent_count = Counter()
        for _, e in items:
            for r in e.relations:
                ent_count[r.from_name] += 1
                ent_count[r.to_name] += 1
        top = [n for n, _ in ent_count.most_common(2)]
        questions += [("entity", f"What is {n} involved in?") for n in top]
        first_rel = next(r for _, e in items for r in e.relations)
        questions.append(
            (
                "relation",
                f"{first_rel.from_name} {first_rel.type.lower().replace('_', ' ')} {first_rel.to_name}",
            )
        )
        questions = questions[:5]

        first_dates = first_rel.event_date
        for kind, q in questions:
            print(f"\n== [{kind}] {q}")
            res = await g.retrieve(q, numbered=True)
            show(res)
        print("\n== context text of the last question (prompt format, first 600 chars)")
        print(res.context[:600])

        if first_dates:
            q = f"{first_rel.from_name} {first_rel.to_name}"
            for label, as_of in (("before", "2000-01-01"), ("at/after", first_dates)):
                r = await g.retrieve(q, numbered=True, as_of=as_of)
                print(f"\n== as_of {as_of} ({label} relation date) for {q!r}")
                show(r)

        print("\n== check_answerable")
        known = f"{first_rel.from_name} {first_rel.to_name}"
        for q in (known, "How did the 1998 Tokyo bakery strike affect croissant prices?"):
            rep = await g.check_answerable(q)
            print(f"  {q!r}: verdict={rep.verdict} missing={rep.missing}")

        print("\n== check_citations")
        res = await g.retrieve(f"{first_rel.from_name} {first_rel.to_name}", numbered=True)
        passage = next((e for e in res.evidence if e.kind == "passage"), None)
        if passage:
            sentence = next(
                (x.strip() for x in " ".join(passage.text.split()).split(". ") if len(x) > 40),
                " ".join(passage.text.split())[:120],
            ).rstrip(".")
            sentence += "."
            good = await g.check_citations(f"{sentence[:-1]} [{passage.n}].", res)
            bad = await g.check_citations("The moon is made of cheese [1].", res)
            print(
                f"  passage quote cited: ok={good.ok} unknown={good.unknown} uncited={good.uncited} unsupported={good.unsupported}"
            )
            print(
                f"  invented claim:      ok={bad.ok} unknown={bad.unknown} uncited={bad.uncited} unsupported={bad.unsupported}"
            )
        else:
            print("  no passage in the result")
    return 0 if not summary.errors else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--backend", default="hydradb", choices=["hydradb", "sqlite"])
    return asyncio.run(main_async(ap.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
