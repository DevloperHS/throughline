"""Compare extraction rules v2 and v3 offline over the cached replies (D-140, issue #27).

Replays the built-in extraction over `data/raw/corpus.json` in the ingest's fixed packs of 3 with
a client that reads only `cache/eval/` and raises on a miss (no provider call, no quota). The same
cached replies are validated twice, once with rules v2 (the built-in graph) and once with v3.

    PYTHONPATH=src python scripts/rules_compare.py [--out data/results/rules_compare_summary.json]
                                                  [--changes .cache/rules_changes.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from throughline.ingest.builtin import CORPUS_PATH
from throughline.ingest.candidates import Candidate, find_candidates
from throughline.ingest.corpus import load_corpus
from throughline.ingest.replay import CacheOnlyClient, replay_builtin
from throughline.ingest.rules import guard_single_valued

ROOT = Path(__file__).resolve().parents[1]


def rel_key(r) -> tuple:
    return (r.quote, frozenset((r.from_name.casefold(), r.to_name.casefold())))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    ap.add_argument(
        "--out", type=Path, default=ROOT / "data" / "results" / "rules_compare_summary.json"
    )
    ap.add_argument("--changes", type=Path, default=ROOT / ".cache" / "rules_changes.json")
    ap.add_argument("--limit", type=int, default=0, help="first N articles only (0 = all)")
    args = ap.parse_args()

    arts = load_corpus(args.corpus)
    if args.limit:
        arts = arts[: args.limit]
    client = CacheOnlyClient()
    # spaCy dominates the run time and is the same for v2 and v3, so it is computed once per text
    # and kept in .cache/ (ignored by git) for the next run.
    memo_path = ROOT / ".cache" / "rules_candidates.json"
    memo: dict[str, list[Candidate]] = {}
    if memo_path.exists():
        raw = json.loads(memo_path.read_text(encoding="utf-8"))
        memo = {k: [Candidate(n, t) for n, t in v] for k, v in raw.items()}

    def candidates(text: str) -> list[Candidate]:
        key = hashlib.sha1(text.encode("utf-8")).hexdigest()
        if key not in memo:
            memo[key] = find_candidates(text)
        return memo[key]

    v2 = replay_builtin(arts, client, "v2", candidates=candidates)
    hits_after_v2 = client.hits
    v3 = replay_builtin(arts, client, "v3", candidates=candidates)
    assert client.misses == 0, "cache misses: the replay needs the committed cache"
    print(
        f"cache hits {hits_after_v2} (v2), {client.hits - hits_after_v2} (v3), "
        f"misses {client.misses}",
        file=sys.stderr,
    )

    rule_hits: Counter[str] = Counter()
    for e in v3:
        rule_hits.update(e.rule_hits)
    whole = guard_single_valued(v3)  # extra: the guard over the whole corpus, not per pack

    hist2 = Counter(r.type for e in v2 for r in e.relations)
    hist3 = Counter(r.type for e in v3 for r in e.relations)

    changes: list[dict] = []
    dropped = retyped = swapped = redated = 0
    for a, e2, e3 in zip(arts, v2, v3, strict=True):
        by3 = {rel_key(r): r for r in e3.relations}
        for r in e2.relations:
            n = by3.get(rel_key(r))
            if n is None:
                dropped += 1
                changes.append(
                    {
                        "kind": "dropped",
                        "url": a.url,
                        "title": a.title,
                        "old": r.type,
                        "from": r.from_name,
                        "to": r.to_name,
                        "quote": r.quote,
                        "old_date": r.event_date,
                        "published": str(a.published_date),
                    }
                )
                continue
            kind = []
            if n.type != r.type:
                retyped += 1
                kind.append("retyped")
            if n.from_name != r.from_name:
                swapped += 1
                kind.append("swapped")
            if n.event_date != r.event_date or n.date_from_text != r.date_from_text:
                redated += 1
                kind.append("redated")
            if kind:
                changes.append(
                    {
                        "kind": "+".join(kind),
                        "url": a.url,
                        "title": a.title,
                        "old": r.type,
                        "new": n.type,
                        "from": r.from_name,
                        "to": r.to_name,
                        "new_from": n.from_name,
                        "new_to": n.to_name,
                        "quote": r.quote,
                        "old_date": r.event_date,
                        "new_date": n.event_date,
                        "date_source": n.date_source,
                        "published": str(a.published_date),
                    }
                )

    memo_path.parent.mkdir(parents=True, exist_ok=True)
    memo_path.write_text(
        json.dumps({k: [[c.name, c.label] for c in v] for k, v in memo.items()}), encoding="utf-8"
    )
    kept2, kept3 = sum(hist2.values()), sum(hist3.values())
    summary = {
        "articles": len(arts),
        "cache_hits_v2": hits_after_v2,
        "cache_misses": client.misses,
        "kept_v2": kept2,
        "kept_v3": kept3,
        "relations_dropped": dropped,
        "relations_retyped": retyped,
        "relations_swapped": swapped,
        "relations_redated": redated,
        "rule_hits_v3": dict(sorted(rule_hits.items())),
        "supersede_guard_extra_over_whole_corpus": whole,
        "type_histogram_v2": dict(sorted(hist2.items(), key=lambda kv: -kv[1])),
        "type_histogram_v3": dict(sorted(hist3.items(), key=lambda kv: -kv[1])),
        "single_valued_v2": {t: hist2.get(t, 0) for t in ("CEO_OF", "WORKS_AT")},
        "single_valued_v3": {t: hist3.get(t, 0) for t in ("CEO_OF", "WORKS_AT")},
        "text_dated_v2": sum(r.date_from_text for e in v2 for r in e.relations),
        "text_dated_v3": sum(r.date_from_text for e in v3 for r in e.relations),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    args.changes.parent.mkdir(parents=True, exist_ok=True)
    args.changes.write_text(json.dumps(changes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
