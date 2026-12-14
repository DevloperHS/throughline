"""Fetch, extract and date a list of URLs; print a table and a JSON summary. No LLM.

Usage:
  python scripts/fetch_check.py URL [URL ...]
  python scripts/fetch_check.py --file urls.txt
  python scripts/fetch_check.py --sample 20 --seed 16        # from data/raw/corpus.json
Flags: --refresh bypass the HTML cache, --delay 1.0 seconds between requests.
One request per URL, no retries.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from throughline.ingest.extract_text import extract_article
from throughline.ingest.fetch import fetch_url


def sample_corpus(path: Path, n: int, seed: int) -> list[dict]:
    """Round-robin over outlets with a fixed seed so every outlet is represented."""
    rows = json.loads(path.read_text("utf-8"))
    rng = random.Random(seed)
    by_outlet: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("url"):
            by_outlet[r.get("source") or "?"].append(r)
    outlets = sorted(by_outlet)
    for o in outlets:
        rng.shuffle(by_outlet[o])
    rng.shuffle(outlets)
    picked: list[dict] = []
    while len(picked) < n and any(by_outlet.values()):
        for o in outlets:
            if by_outlet[o] and len(picked) < n:
                picked.append(by_outlet[o].pop())
    return picked


def run(items: list[dict], refresh: bool, delay: float) -> list[dict]:
    out = []
    for i, item in enumerate(items):
        url = item["url"]
        res = fetch_url(url, refresh=refresh)
        row = {
            "url": url,
            "status": res.status,
            "reason": res.reason,
            "title": None,
            "outlet": None,
            "date": None,
            "date_source": None,
            "chars": 0,
            "seconds": round(res.seconds, 2),
            "from_cache": res.from_cache,
            "dataset_outlet": item.get("source"),
            "dataset_chars": len(item["body"]) if item.get("body") else None,
        }
        if res.html is not None:
            ex = extract_article(res.html, res.url_final)
            row.update(
                title=ex.title,
                outlet=ex.outlet,
                date=ex.published_at.date().isoformat() if ex.published_at else None,
                date_source=ex.date_source,
                chars=len(ex.text),
                reason=ex.reason,
            )
        out.append(row)
        if delay and i < len(items) - 1 and not res.from_cache:
            time.sleep(delay)
    return out


def summarise(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["reason"] is None]
    dated = [r for r in ok if r["date"]]
    return {
        "total": len(rows),
        "success": len(ok),
        "success_rate": round(len(ok) / len(rows), 3) if rows else 0.0,
        "date_found": len(dated),
        "date_found_rate_of_success": round(len(dated) / len(ok), 3) if ok else 0.0,
        "reasons": dict(Counter(r["reason"] or "ok" for r in rows)),
        "date_sources": dict(Counter(r["date_source"] for r in ok)),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--file")
    ap.add_argument("--sample", type=int)
    ap.add_argument("--seed", type=int, default=16)
    ap.add_argument("--corpus", default="data/raw/corpus.json")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--out", help="write full rows and summary JSON here")
    a = ap.parse_args()
    items = [{"url": u} for u in a.urls]
    if a.file:
        items += [
            {"url": ln.strip()}
            for ln in Path(a.file).read_text("utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")
        ]
    if a.sample:
        items += sample_corpus(Path(a.corpus), a.sample, a.seed)
    if not items:
        ap.error("give URLs, --file or --sample")
    rows = run(items, a.refresh, a.delay)
    print(
        f"{'status':>6} {'reason':<22} {'outlet':<18} {'date':<10} {'source':<17} "
        f"{'chars':>6} {'s':>5}  title | url"
    )
    for r in rows:
        print(
            f"{r['status']:>6} {(r['reason'] or 'ok'):<22} {(r['outlet'] or '-')[:18]:<18} "
            f"{r['date'] or '-':<10} {(r['date_source'] or '-'):<17} {r['chars']:>6} "
            f"{r['seconds']:>5}  {(r['title'] or '-')[:40]} | {r['url']}"
        )
    summary = summarise(rows)
    print(json.dumps(summary, indent=2))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
