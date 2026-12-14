"""Write the text of a corpus article to a file, for the "Paste text instead" step of the demo.

The TechCrunch timeline article no longer exists at its URL (the site redirects and ends in a
404), so the demo pastes the saved text from the MultiHop-RAG dataset copy. The text is a real
article, not invented; the demo says where it came from. Not committed: it is third-party text
and `data/raw/` is git-ignored.

    python scripts/demo_article.py                      # the default: the timeline article
    python scripts/demo_article.py --match some-url-part
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MATCH = "a-timeline-of-sam-altmans-firing"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--match", default=DEFAULT_MATCH, help="part of the article URL")
    ap.add_argument("--out", default=str(ROOT / ".cache" / "demo" / "paste.txt"))
    args = ap.parse_args()
    corpus = json.loads((ROOT / "data" / "raw" / "corpus.json").read_text(encoding="utf-8"))
    hits = [a for a in corpus if args.match in a["url"]]
    if len(hits) != 1:
        print(f"expected one article for {args.match!r}, found {len(hits)}")
        return 1
    art = hits[0]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(art["body"], encoding="utf-8")
    print(f"wrote {out} ({len(art['body'])} characters)")
    print(f"Title:  {art['title']}")
    print(f"Date:   {art['published_at'][:10]}")
    print(f"Link:   {art['url']}")
    print(f"Outlet: {art['source']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
