"""Answer pipeline end to end on SQLiteStore with the scripted fake provider (no network)."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime

import pytest

pytest.importorskip("selfgraph")

from throughline.answer import ask  # noqa: E402
from throughline.graph import open_graph  # noqa: E402
from throughline.llm.providers.fake import FakeProvider  # noqa: E402
from throughline.llm.types import LLMError  # noqa: E402

from . import answer_support as sup  # noqa: E402

QUESTION = "Who acquired Beta Inc?"
CEO_QUESTION = "Who is the CEO of Acme Corp?"


@pytest.fixture
def cfg(tmp_path):
    return sup.graph_config(tmp_path)


def passage_answer(call, needle="acquired Beta Inc", text="Acme Corp acquired Beta Inc"):
    """A good scripted answer: cites the evidence item holding ``needle``."""
    n = sup.numbers_with(call.prompt, needle)[0]
    return f"{text} [{n}]."


def run_ask(tmp_path, cfg, provider, question=QUESTION, *, workspace=sup.USER, **kw):
    client, ledger = sup.make_client(tmp_path, provider)

    async def go():
        async with open_graph(workspace.namespace, config=cfg) as g:
            return await ask(
                workspace, question, graph=g, catalog=sup.catalog(), client=client, **kw
            )

    return asyncio.run(go()), client, ledger


@pytest.fixture
def populated(cfg):
    sup.run(sup.populate(cfg))
    return cfg


def test_answered_with_numbered_citations_sources_path_and_cost(tmp_path, populated):
    provider = FakeProvider(responder=passage_answer)
    ans, _, _ = run_ask(tmp_path, populated, provider, answerable_gate=True)
    assert ans.state == "answered" and ans.answerable_verdict == "answerable"
    assert ans.citation_check.passed and not ans.citation_check.retried
    assert ans.citation_check.problems == []
    assert len(provider.calls) == 1 and ans.cost.calls == 1

    # every [n] in the answer matches a source row (A-05)
    import re

    cited = {int(n) for n in re.findall(r"\[(\d+)\]", ans.answer)}
    assert cited and {s.n for s in ans.sources} == cited
    [src] = ans.sources
    assert src.url == sup.URL_ACQ and src.title == "Acme buys Beta" and src.outlet == "TechCrunch"
    assert src.published_at.startswith("2023-10-07") and "acquired Beta Inc" in src.passage
    assert src.kind == "passage"

    # path: the relation behind the cited article links the question's entity to the answer's
    [hop] = ans.path
    assert (hop.from_entity, hop.relation, hop.to_entity) == ("Beta Inc", "ACQUIRED", "Acme Corp")
    assert hop.reversed and hop.date == "2023-10-07" and hop.sources == [src.n]
    assert not ans.path_truncated and ans.path_reason is None

    assert ans.verdict["kind"] in ("entity", "text")
    assert ans.evidence_hash and sup.URL_ACQ in ans.evidence_urls
    assert ans.cost.spent_usd == 0.0 and ans.cost.list_price_usd is None
    assert ans.cost.tokens_in > 0 and ans.cost.model == "m1" and not ans.cost.cache_hit
    assert ans.cost.prompt_version == "answer.v1"
    d = ans.to_dict()
    json.dumps(d)  # response shape is JSON serialisable
    for key in (
        "question", "workspace_id", "as_of", "known_at", "generated_at", "state", "answer",
        "verdict", "path", "path_truncated", "sources", "citation_check", "answerable_verdict",
        "abstain", "cost", "evidence_hash", "evidence_urls",
    ):  # fmt: skip
        assert key in d
    assert d["path"][0]["from"] == "Beta Inc" and d["path"][0]["sources"] == [src.n]


def test_not_answerable_abstains_with_zero_provider_calls(tmp_path, populated):
    provider = FakeProvider(default="should never be called")
    ans, _, ledger = run_ask(
        tmp_path, populated, provider, "What is the weather on Mars?", answerable_gate=True
    )
    assert ans.state == "abstain" and ans.answerable_verdict == "not_answerable"
    assert provider.calls == [] and ans.cost.calls == 0 and ledger.entries() == []
    assert ans.answer is None and ans.verdict == {"kind": "abstain", "value": "abstain"}
    assert ans.abstain["reason"] == "not_answerable"
    assert set(ans.abstain["missing"]) >= {"weather", "mars"}
    assert ans.sources == [] and ans.path == []


def test_as_of_before_every_article_abstains(tmp_path, populated):
    provider = FakeProvider(default="never")
    ans, _, _ = run_ask(tmp_path, populated, provider, as_of="2023-10-01")
    assert ans.state == "abstain" and provider.calls == [] and ans.as_of == "2023-10-01"
    assert ans.abstain["reason"] in ("not_answerable", "no_evidence")


def test_bad_citation_then_good_retry_counts_two_calls(tmp_path, populated):
    provider = FakeProvider(
        responder=lambda call: (
            "Acme Corp acquired Beta Inc [9]."
            if "Previous answer" not in call.prompt
            else passage_answer(call)
        )
    )
    ans, _, ledger = run_ask(tmp_path, populated, provider)
    assert len(provider.calls) == 2 and ans.cost.calls == 2 and len(ledger.entries()) == 2
    assert ans.state == "answered" and ans.citation_check.passed and ans.citation_check.retried
    retry_prompt = provider.calls[1].prompt
    assert "Previous answer: Acme Corp acquired Beta Inc [9]." in retry_prompt
    assert "[9] is not in the evidence" in retry_prompt
    assert ans.cost.tokens_in == sum(max(1, len(c.prompt) // 4) for c in provider.calls)


def test_unknown_number_is_flagged(tmp_path, populated):
    provider = FakeProvider(default="Acme Corp acquired Beta Inc [9].")
    ans, _, _ = run_ask(tmp_path, populated, provider)
    assert not ans.citation_check.passed
    assert {"kind": "unknown", "numbers": [9]} in ans.citation_check.problems


def test_bad_twice_returns_failed_check_with_problems(tmp_path, populated):
    provider = FakeProvider(
        responder=lambda call: f"Acme Corp acquired Beta Inc. {passage_answer(call)}"
    )
    ans, _, _ = run_ask(tmp_path, populated, provider)
    assert len(provider.calls) == 2  # exactly one retry, never more
    assert ans.state == "answered" and ans.answer
    assert ans.citation_check.passed is False and ans.citation_check.retried is True
    [problem] = ans.citation_check.problems
    assert problem["kind"] == "uncited" and "Acme Corp acquired Beta Inc." in problem["sentence"]


def test_unsupported_sentence_is_flagged_and_names_missing_words(tmp_path, populated):
    provider = FakeProvider(
        responder=lambda call: passage_answer(call, text="Acme Corp bought Beta Inc for billions")
    )
    ans, _, _ = run_ask(tmp_path, populated, provider)
    assert ans.citation_check.passed is False
    kinds = {p["kind"] for p in ans.citation_check.problems}
    assert kinds == {"unsupported"}
    assert set(ans.citation_check.problems[0]["missing"]) >= {"bought", "billions"}
    assert "quote the cited evidence" in provider.calls[1].prompt.lower().replace("\n", " ")


def test_insufficient_information_is_an_abstain_without_citation_check(tmp_path, populated):
    provider = FakeProvider(default="Insufficient information.")
    ans, _, _ = run_ask(tmp_path, populated, provider)
    assert ans.state == "abstain" and ans.abstain["reason"] == "insufficient_information"
    assert ans.answer is None and ans.verdict["kind"] == "abstain"
    assert len(provider.calls) == 1 and ans.cost.calls == 1
    assert ans.citation_check.checked is False and ans.citation_check.passed
    assert ans.abstain["related"] and ans.abstain["related"][0]["url"] == sup.URL_ACQ
    assert ans.evidence_hash  # the context was non-empty, only the model abstained


def test_as_of_hides_a_later_article(tmp_path, populated):
    seen = []

    def responder(call):
        seen.append(call.prompt)
        return passage_answer(call, "CEO of Acme Corp", "Ann Lee is the CEO of Acme Corp")

    ans, _, _ = run_ask(
        tmp_path, populated, FakeProvider(responder=responder), CEO_QUESTION, as_of="2023-11-01"
    )
    assert ans.state == "answered" and ans.citation_check.passed
    assert sup.URL_LATE not in ans.evidence_urls and "Bob Lee" not in seen[0]
    cutoff = datetime(2023, 11, 1, tzinfo=UTC)
    assert all(datetime.fromisoformat(s.published_at) <= cutoff for s in ans.sources)
    assert ans.as_of == "2023-11-01"

    later, _, _ = run_ask(
        tmp_path, populated, FakeProvider(responder=responder), CEO_QUESTION, as_of="2023-12-01"
    )
    assert sup.URL_LATE in later.evidence_urls and "Bob Lee" in seen[-1]
    assert later.evidence_hash != ans.evidence_hash


def test_as_of_never_shows_a_source_published_after_it_even_if_selfgraph_does(tmp_path, populated):
    """A relation dated early but sourced from a later article must not leak (SPEC 6.3)."""
    sup.run(_write_backdated(populated))
    seen = []

    def responder(call):
        seen.append(call.prompt)
        return "Insufficient information."

    ans, _, _ = run_ask(
        tmp_path, populated, FakeProvider(responder=responder), "Who acquired Gamma Ltd?",
        as_of="2023-10-20",
    )  # fmt: skip
    assert "late.test" not in " ".join(ans.evidence_urls)
    assert all("late.test" not in p for p in seen)
    assert all("Gamma" not in p.split("Question:")[1].split("Evidence:")[1] for p in seen)


async def _write_backdated(cfg):
    from throughline.graph.writer import write_article
    from throughline.ingest.analyse import ArticleExtraction

    art = sup.article(
        "https://late.test/gamma",
        "Acme Corp acquired Gamma Ltd last month.",
        "2023-12-01T09:00:00",
        "Gamma deal",
        "Late News",
    )
    rels = [
        sup.relation(
            "ACQUIRED", sup.ACME, ("Gamma Ltd", "Organization"), "2023-10-10", "acquired Gamma Ltd"
        )
    ]
    async with open_graph(sup.USER.namespace, config=cfg) as g:
        await write_article(g, sup.USER, art, ArticleExtraction(url=art.url, relations=rels))


def test_known_at_reproduces_the_earlier_state(tmp_path, cfg):
    sup.run(sup.populate(cfg, only=[0]))
    time.sleep(0.05)
    stamp = datetime.now(UTC).isoformat()
    time.sleep(0.05)
    sup.run(sup.populate(cfg, only=[1]))

    def responder(call):
        return passage_answer(call, "CEO of Acme Corp", "Ann Lee is the CEO of Acme Corp")

    then, _, _ = run_ask(tmp_path, cfg, FakeProvider(responder=responder), CEO_QUESTION,
                         known_at=stamp)  # fmt: skip
    now, _, _ = run_ask(tmp_path, cfg, FakeProvider(responder=responder), CEO_QUESTION)
    assert sup.URL_LATE not in then.evidence_urls and sup.URL_LATE in now.evidence_urls
    assert then.known_at == stamp and then.state == "answered"
    assert then.evidence_hash != now.evidence_hash


def test_evidence_hash_is_stable_and_follows_the_evidence(tmp_path, cfg):
    sup.run(sup.populate(cfg, only=[0]))
    a, _, _ = run_ask(tmp_path, cfg, FakeProvider(responder=passage_answer), QUESTION)
    b, _, _ = run_ask(tmp_path, cfg, FakeProvider(responder=passage_answer), QUESTION)
    assert a.evidence_hash == b.evidence_hash and a.evidence_urls == b.evidence_urls
    sup.run(sup.populate(cfg, only=[1]))  # an article that changes what the question retrieves
    c, _, _ = run_ask(tmp_path, cfg, FakeProvider(responder=passage_answer), QUESTION)
    assert c.evidence_hash != a.evidence_hash


def test_second_identical_ask_is_a_cache_hit_with_no_provider_call(tmp_path, populated):
    provider = FakeProvider(responder=passage_answer)
    client, ledger = sup.make_client(tmp_path, provider)

    async def go():
        async with open_graph(sup.USER.namespace, config=populated) as g:
            first = await ask(sup.USER, QUESTION, graph=g, catalog=sup.catalog(), client=client)
            second = await ask(sup.USER, QUESTION, graph=g, catalog=sup.catalog(), client=client)
            return first, second

    first, second = asyncio.run(go())
    assert len(provider.calls) == 1
    assert not first.cost.cache_hit and second.cost.cache_hit
    assert second.cost.calls == 0 and second.cost.llm_seconds == 0.0
    assert second.answer == first.answer and second.sources == first.sources
    assert second.cost.tokens_in == first.cost.tokens_in  # tokens of the original call
    assert [e.cache_hit for e in ledger.entries()] == [False, True]


def test_purpose_ask_uses_answer_role_local_cache_and_config(tmp_path, populated):
    provider = FakeProvider(responder=passage_answer)
    ans, client, _ = run_ask(tmp_path, populated, provider)
    [call] = provider.calls
    assert call.model == "m1"  # the answer role's chain, nothing hard-coded
    assert call.max_tokens == 120 and call.temperature == 0.0
    assert call.thinking == {"x": 1}  # the model's configured thinking is applied by the client
    assert call.json_schema is None
    assert list((tmp_path / ".cache" / "llm").glob("*.json"))
    assert not (tmp_path / "cache" / "eval").exists() or not list(
        (tmp_path / "cache" / "eval").glob("*.json")
    )


def test_eval_purpose_uses_the_pinned_model_and_committed_cache(tmp_path, populated):
    provider = FakeProvider(responder=passage_answer)
    ans, _, _ = run_ask(tmp_path, populated, provider, purpose="eval_graph")
    [call] = provider.calls
    assert call.model == "pin" and ans.cost.model == "pin"
    assert list((tmp_path / "cache" / "eval").glob("*.json"))
    assert not list((tmp_path / ".cache" / "llm").glob("*.json"))


def test_provider_failure_is_an_error_state_not_an_exception(tmp_path, populated):
    provider = FakeProvider([LLMError("boom: provider said no")])
    ans, _, _ = run_ask(tmp_path, populated, provider)
    assert ans.state == "error" and ans.answer is None
    assert ans.error.startswith("LLMError") and "boom" in ans.error
    assert ans.verdict["kind"] == "abstain" and ans.sources == []
    assert ans.cost.seconds >= 0


def test_builtin_workspace_reads_the_same_way(tmp_path, cfg):
    sup.run(sup.populate(cfg, workspace=sup.BUILTIN))
    provider = FakeProvider(responder=passage_answer)
    ans, _, _ = run_ask(tmp_path, cfg, provider, workspace=sup.BUILTIN)
    assert ans.workspace_id == "builtin_multihop" and ans.state == "answered"


QUESTIONS_20 = [
    "Who acquired Beta Inc?",
    "Which company acquired Beta Inc?",
    "Which organization bought Beta Inc?",
    "What company took over Beta Inc?",
    "Did Acme Corp acquire Beta Inc?",
    "Was Beta Inc acquired by Acme Corp?",
    "When did Acme Corp acquire Beta Inc?",
    "What did Acme Corp acquire?",
    "Who is the CEO of Acme Corp?",
    "Who runs Acme Corp?",
    "Is Ann Lee the CEO of Acme Corp?",
    "Who leads the company that acquired Beta Inc?",
    "What was announced about Beta Inc?",
    "What happened between Acme Corp and Beta Inc?",
    "Was the purchase price of Beta Inc disclosed?",
    "Which deal was announced on Monday?",
    "What did Acme Corp announce?",
    "Tell me about Acme Corp and Beta Inc.",
    "Who bought Beta Inc and who is its CEO?",
    "Did Beta Inc get acquired?",
]


def test_every_citation_in_20_answers_matches_a_source_row(tmp_path, populated):
    """A-05: `[n]` in the answer text and the source rows agree, on 20 stored answers."""
    import re

    def responder(call):
        # cite every passage that mentions the acquisition, in a mix of marker styles
        ns = sup.numbers_with(call.prompt, "acquired Beta Inc")
        marker = f"[{ns[0]}]" if len(ns) == 1 else "[" + ", ".join(map(str, ns)) + "]"
        return f"Acme Corp acquired Beta Inc {marker}."

    answers = []
    for q in QUESTIONS_20:
        provider = FakeProvider(responder=responder)
        ans, _, _ = run_ask(tmp_path, populated, provider, q)
        if ans.state == "abstain":  # a question the graph cannot ground abstains, with no [n]
            assert ans.answer is None and ans.sources == []
            continue
        answers.append(ans)
    assert len(answers) >= 15  # most variants are grounded, so the check is not vacuous
    for ans in answers:
        cited = {
            int(n) for grp in re.findall(r"\[([\d,\s]+)\]", ans.answer) for n in grp.split(",")
        }
        rows = {s.n: s for s in ans.sources}
        assert cited and set(rows) == cited, (ans.question, ans.answer, set(rows))
        for s in rows.values():
            assert s.url and s.title and s.passage and s.published_at
        assert ans.citation_check.passed, (ans.question, ans.citation_check.problems)
        stored = json.loads(json.dumps(ans.to_dict()))  # survives storage as JSON
        assert {s["n"] for s in stored["sources"]} == cited


def test_gate_is_off_by_default_and_the_model_decides(tmp_path, populated):
    """With the gate off an off-topic question is not stopped by check_answerable: retrieval
    comes back empty here, so it still abstains with no LLM call; verdict is not recorded."""
    provider = FakeProvider(default="never")
    ans, _, _ = run_ask(tmp_path, populated, provider, "What is the weather on Mars?")
    assert ans.state == "abstain" and ans.answerable_verdict is None
    assert ans.abstain["reason"] == "no_evidence" and provider.calls == []
