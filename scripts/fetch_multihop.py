"""Download MultiHop-RAG ``corpus.json`` and ``MultiHopRAG.json`` into ``data/raw/``.

Usage: ``python scripts/fetch_multihop.py [--record] [--force]``

Files are written atomically (temp file, then rename), their size and sha256 are printed, and
the hash is compared with the one pinned in ``config/workspaces.toml``. ``--record`` writes the
hashes into the config when none is pinned yet (first run). Never run by tests or CI.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tomllib
from pathlib import Path

import httpx

from throughline.ingest.corpus import sha256_file, verify_sha256

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "workspaces.toml"


def download(url: str, dest: Path) -> None:
    """Stream ``url`` to ``dest`` through a temp file in the same directory."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as resp:
            resp.raise_for_status()
            with tmp.open("wb") as fh:
                for chunk in resp.iter_bytes(1 << 16):
                    fh.write(chunk)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def record_hash(config_text: str, file_key: str, digest: str) -> str:
    """Return ``config_text`` with ``[dataset.files.<file_key>]`` sha256 set to ``digest``."""
    pattern = re.compile(
        rf'(\[dataset\.files\.{re.escape(file_key)}\][^\[]*?sha256\s*=\s*")[^"]*(")', re.S
    )
    new, n = pattern.subn(lambda m: f"{m.group(1)}{digest}{m.group(2)}", config_text)
    if n != 1:
        raise ValueError(f"could not find sha256 for {file_key} in config")
    return new


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="pin hashes that are still empty")
    parser.add_argument("--force", action="store_true", help="download even if the file exists")
    args = parser.parse_args(argv)

    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))["dataset"]
    raw_dir = ROOT / cfg["raw_dir"]
    text = CONFIG.read_text(encoding="utf-8")
    failed = False
    for key, spec in cfg["files"].items():
        dest = raw_dir / spec["name"]
        if args.force or not dest.exists():
            url = f"{cfg['base_url']}/{spec['name']}"
            print(f"downloading {url}")
            download(url, dest)
        digest = sha256_file(dest)
        print(f"{spec['name']}: {dest.stat().st_size} bytes, sha256 {digest}")
        pinned = spec.get("sha256", "")
        if not pinned:
            if args.record:
                text = record_hash(text, key, digest)
                print(f"  recorded in {CONFIG.relative_to(ROOT)}")
            else:
                print("  no pinned hash (rerun with --record to pin it)")
        elif not verify_sha256(dest, pinned):
            print(f"  MISMATCH: pinned {pinned}", file=sys.stderr)
            failed = True
        else:
            print("  matches the pinned hash")
    if args.record:
        CONFIG.write_text(text, encoding="utf-8", newline="\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
