"""Ask questions against the real built-in workspace (HydraDB namespace ``builtin_multihop``).

Usage:
    python scripts/ask_sample.py "Who acquired ...?"        # one question
    python scripts/ask_sample.py                            # the 3 built-in example questions
    python scripts/ask_sample.py --as-of 2023-11-01 "..."   # time-travel read

The graph is read only. Answers use purpose ``ask`` (role ``answer``, local cache ``.cache/llm/``)
through the default LLM client; the API key is read from the environment or ``.env`` by the client
and is never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from throughline.answer import CorpusCatalog, ask, load_answer_config
from throughline.answer.types import Answer
from throughline.graph import open_graph
from throughline.llm.client import get_default_client
from throughline.workspaces import load_workspaces

WORKSPACE_ID = "builtin_multihop"


def render(ans: Answer) -> str:
    out = [f"Q: {ans.question}", f"state: {ans.state}   check_answerable: {ans.answerable_verdict}"]
    if ans.as_of or ans.known_at:
        out.append(f"as_of: {ans.as_of}   known_at: {ans.known_at}")
    if ans.state == "answered":
        out.append(f"A: {ans.answer}")
        out.append(f"verdict: {ans.verdict['kind']} = {ans.verdict['value']!r}")
    elif ans.state == "abstain":
        a = ans.abstain or {}
        out.append(f"A: {a.get('message')}  (reason: {a.get('reason')})")
        if a.get("missing"):
            out.append(f"missing: {', '.join(a['missing'])}")
        for r in a.get("related", []):
            out.append(f"related, not answering: {r['title']}  {r['url']}")
        if a.get("note"):
            out.append(f"note: {a['note']}")
    else:
        out.append(f"error: {ans.error}")
    for s in ans.sources:
        when = (s.published_at or "")[:10]
        out.append(f"  [{s.n}] {s.title} | {s.outlet} | {when} | {s.url}")
        out.append(f"      {s.passage[:160].strip()!r}")
    if ans.path:
        chain = ans.path[0].from_entity
        for h in ans.path:
            arrow = f"<-[{h.relation}, {h.date}]-" if h.reversed else f"-[{h.relation}, {h.date}]->"
            chain += f" {arrow} {h.to_entity}"
        more = " (truncated, full list in path_all)" if ans.path_truncated else ""
        out.append(f"path: {chain}{more}")
        out.append(f"      hop sources: {[h.sources for h in ans.path]}")
    elif ans.state == "answered":
        out.append(f"path: none ({ans.path_reason})")
    cc = ans.citation_check
    out.append(
        f"citation check: {'passed' if cc.passed else 'FAILED'}   retried: {cc.retried}"
        f"   checked: {cc.checked}"
    )
    for p in cc.problems:
        out.append(f"  problem: {json.dumps(p)}")
    c = ans.cost
    out.append(
        f"cost: calls={c.calls} tokens_in={c.tokens_in} tokens_out={c.tokens_out} "
        f"seconds={c.seconds:.1f} llm_seconds={c.llm_seconds:.1f} cache_hit={c.cache_hit} "
        f"model={c.model} spent_usd={c.spent_usd} list_price_usd={c.list_price_usd}"
    )
    out.append(f"context: {ans.context}   evidence_hash: {(ans.evidence_hash or '')[:12]}")
    return "\n".join(out)


async def run(args: argparse.Namespace) -> int:
    workspace = load_workspaces()[WORKSPACE_ID]
    questions = args.questions or [e.question for e in workspace.examples]
    cfg = load_answer_config()
    catalog = CorpusCatalog()
    if len(catalog) == 0:
        print("note: data/raw/corpus.json not found; sources show their URL as the title")
    client = get_default_client()
    async with open_graph(workspace.namespace, backend="hydradb") as graph:
        for question in questions:
            ans = await ask(
                workspace,
                question,
                graph=graph,
                catalog=catalog,
                client=client,
                as_of=args.as_of,
                known_at=args.known_at,
                purpose="ask",
                config=cfg,
                context_budget_tokens=args.budget,
                retrieval_budget_tokens=args.fetch_budget,
                k=args.k,
            )
            print(json.dumps(ans.to_dict(), indent=2) if args.json else render(ans))
            print("-" * 78)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Ask the built-in workspace (read only).")
    p.add_argument("questions", nargs="*", help="questions; none = the 3 example questions")
    p.add_argument("--as-of", dest="as_of")
    p.add_argument("--known-at", dest="known_at")
    p.add_argument("--k", type=int)
    p.add_argument("--budget", type=int, help="prompt context budget in tokens")
    p.add_argument("--fetch-budget", type=int, help="SelfGraph retrieve budget_tokens")
    p.add_argument("--json", action="store_true")
    return asyncio.run(run(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
