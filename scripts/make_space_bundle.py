"""Assemble a clean directory the owner can push to a Hugging Face Docker Space.

Usage: ``python scripts/make_space_bundle.py [--out dist/space]``

The bundle holds the Dockerfile, the Space README (front matter from ``deploy/hf-space/``) and
only what the image copies: ``src/``, ``web/``, ``config/``, ``cache/`` (committed extraction and
demo replies), ``scripts/``, ``data/results`` and ``data/sample_ids.json``. No ``.env``, no tests,
no docs, no git history. Then, from the printed directory:

    git init && git add -A && git commit -m "Throughline Space"
    git remote add space https://huggingface.co/spaces/<user>/<space>
    git push space HEAD:main

The Space builds the image itself. Nothing here talks to Hugging Face.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRS = ["src", "web", "config", "cache", "scripts", "data/results"]
FILES = [
    "Dockerfile",
    ".dockerignore",
    "pyproject.toml",
    "LICENSE",
    "NOTICE",
    "data/sample_ids.json",
]
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info", ".DS_Store")


def build(out: Path) -> list[str]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for d in DIRS:
        shutil.copytree(ROOT / d, out / d, ignore=SKIP)
    for f in FILES:
        dest = out / f
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, dest)
    shutil.copy2(ROOT / "deploy" / "hf-space" / "README.md", out / "README.md")
    names = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    bad = [n for n in names if Path(n).name in (".env",) or ".cache/" in n.replace("\\", "/")]
    if bad:
        raise SystemExit(f"refusing to bundle: {bad}")
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "space")
    args = ap.parse_args()
    names = build(args.out)
    size = sum((args.out / n).stat().st_size for n in names)
    print(f"bundle: {args.out}  ({len(names)} files, {size / 1e6:.1f} MB)")
    print("next: cd into it, git init, add the Space remote and push (see docs/deploy.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
