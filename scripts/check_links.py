"""Check that every relative link in README.md and docs/*.md points at an existing file.

Usage: python scripts/check_links.py   (no network; http, mailto and pure #anchor links are skipped)
Exit code 1 and one line per broken link when something does not resolve.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|!\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^\s*(```|~~~)")


def links(text: str):
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for m in LINK.finditer(line):
            yield lineno, m.group(1) or m.group(2)


def main() -> int:
    files = [ROOT / "README.md", ROOT / "AGENTS.md", *sorted((ROOT / "docs").glob("*.md"))]
    broken = 0
    checked = 0
    for f in files:
        if not f.is_file():
            continue
        for lineno, target in links(f.read_text(encoding="utf-8")):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
                continue
            path = unquote(target.split("#", 1)[0])
            if not path:
                continue
            checked += 1
            if not (f.parent / path).resolve().exists():
                broken += 1
                print(f"BROKEN {f.relative_to(ROOT)}:{lineno} -> {target}")
    print(f"checked {checked} relative links, {broken} broken")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
