"""Run the full extraction on a seeded sample of the real built-in corpus and print the results.

Usage: python scripts/extract_sample.py [--n 20] [--seed 42] [--pack 3] [--show 12]

The sample is `random.Random(seed).sample(range(len(corpus)), n)`, kept in corpus order, so the
same seed always gives the same articles. Uses the purpose `user_extract`: replies go to
`.cache/llm/` (ignored), never to the committed cache. Needs the provider key in the environment
or `.env`; the key is never printed. Writes `.cache/extract_sample.json`.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from throughline.ingest.analyse import (  # noqa: E402
    PROMPT_VERSION,
    analyse_articles,
    prompt_id,
)
from throughline.ingest.candidates import find_candidates  # noqa: E402
from throughline.ingest.corpus import load_corpus  # noqa: E402
from throughline.llm.client import get_default_client  # noqa: E402

CORPUS = ROOT / "data" / "raw" / "corpus.json"
OUT = ROOT / ".cache" / "extract_sample.json"


def pick(articles: list, n: int, seed: int) -> list:
    idx = sorted(random.Random(seed).sample(range(len(articles)), n))
    return [articles[i] for i in idx]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--pack", type=int, default=3)
    ap.add_argument("--show", type=int, default=12, help="relations to print")
    args = ap.parse_args(argv)

    articles = pick(load_corpus(CORPUS), args.n, args.seed)
    client = get_default_client()
    start = len(client.ledger.entries())

    # spaCy time per article (also warms the model; the load itself is timed separately)
    t0 = time.perf_counter()
    find_candidates("warm up")
    load_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    for a in articles:
        find_candidates(a.body)
    spacy_s = (time.perf_counter() - t0) / len(articles)

    t0 = time.perf_counter()
    results = analyse_articles(articles, client=client, pack=args.pack, purpose="user_extract")
    wall = time.perf_counter() - t0
    entries = client.ledger.entries()[start:]

    print(f"prompt {prompt_id()}  pack={args.pack}  seed={args.seed}  wall={wall:.1f}s")
    print(f"spaCy: load {load_s:.1f}s, {spacy_s:.2f}s per article (full text)")
    print()
    hdr = f"{'#':>2} {'ents':>4} {'rels':>4} {'raw':>4} {'cand':>4} {'trunc':>5} {'calls':>5} "
    print(hdr + f"{'tok_in':>7} {'tok_out':>7} {'sec':>6} {'stock':>5}  title")
    for i, r in enumerate(results, 1):
        print(
            f"{i:>2} {len(r.entities):>4} {len(r.relations):>4} {r.raw_relations:>4} "
            f"{len(r.candidates):>4} {str(r.truncated):>5} {r.calls:>5.2f} {r.tokens_in:>7.0f} "
            f"{r.tokens_out:>7.0f} {r.seconds:>6.1f} {r.stock_calls_estimate:>5}  "
            f"{r.title[:44]}{'  FAILED' if r.failed else ''}"
        )

    ok = [e for e in entries if e.status == "ok" and not e.cache_hit]
    bad = [e for e in entries if e.status != "ok"]
    print(
        f"\nprovider calls: {len(ok)} ok, {len(bad)} failed/limited, "
        f"{sum(e.cache_hit for e in entries)} cache hits"
    )
    for e in ok:
        print(f"  call: model={e.model} in={e.tokens_in} out={e.tokens_out} {e.seconds:.1f}s")
    for e in bad:
        print(f"  limited: status={e.status} wait={e.wait_seconds:.1f}s model={e.model}")

    drops: Counter[str] = Counter()
    for r in results:
        drops.update(r.drops)
    raw = sum(r.raw_relations for r in results)
    kept = sum(len(r.relations) for r in results)
    per = [len(r.relations) for r in results if not r.failed]
    print("\ndrops:", dict(drops))
    print(
        f"relations: raw {raw}, kept {kept}; per article mean {statistics.mean(per):.1f} "
        f"min {min(per)} max {max(per)}"
    )
    print(
        f"quote verified: {raw - drops['quote_unverified'] - drops['no_quote']}/{raw} of raw; "
        f"{sum(r.quote_verified for x in results for r in x.relations)}/{kept} of kept"
    )
    print(f"failed articles: {sum(r.failed for r in results)}")
    print(
        f"totals: calls {sum(r.calls for r in results):.1f}, "
        f"tokens in {sum(r.tokens_in for r in results):.0f}, "
        f"out {sum(r.tokens_out for r in results):.0f}, "
        f"stock estimate {sum(r.stock_calls_estimate for r in results)} calls"
    )

    rng = random.Random(args.seed)
    pool = [(r, x) for r in results for x in r.relations]
    print(f"\n{min(args.show, len(pool))} sample relations:")
    for r, x in rng.sample(pool, min(args.show, len(pool))):
        print(
            f"- [{x.from_type}] {x.from_name} -{x.type}-> [{x.to_type}] {x.to_name}  "
            f'({x.event_date})\n    "{x.quote}"  <- {r.title[:50]}'
        )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "prompt": PROMPT_VERSION,
                "prompt_id": prompt_id(),
                "seed": args.seed,
                "pack": args.pack,
                "spacy_seconds_per_article": spacy_s,
                "drops": dict(drops),
                "ledger": [vars(e) for e in entries],
                "articles": [r.to_dict() for r in results],
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    print(f"\nsaved {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
