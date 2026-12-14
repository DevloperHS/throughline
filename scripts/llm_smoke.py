"""Make one real call through the default LLM client and print the outcome.

Usage: python scripts/llm_smoke.py MODEL
Needs the provider key in the environment (or .env). The key is never printed.
"""

from __future__ import annotations

import argparse
import json
import sys

from throughline.llm.client import get_default_client

PROMPT = "Reply with the single word: ok"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One real LLM call through the default client.")
    parser.add_argument("model", help="model id from config/providers.toml")
    args = parser.parse_args(argv)

    client = get_default_client()
    result = client.complete(PROMPT, purpose="smoke", model=args.model, max_tokens=16)
    print(f"text: {result.text.strip()}")
    print(f"tokens_in: {result.tokens_in}  tokens_out: {result.tokens_out}")
    print(f"seconds: {result.seconds:.2f}  cache_hit: {result.cache_hit}")
    from throughline.llm.ledger import summarize

    print("ledger:", json.dumps(summarize(client.ledger.entries()), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
