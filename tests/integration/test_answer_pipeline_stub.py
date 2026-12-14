"""Pipeline edge cases with a stub graph (no store): arguments, filters, errors, long paths."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("selfgraph")

import selfgraph  # noqa: E402
from selfgraph import ContextEvidence, Entity, Relation, RetrievalResult, Subgraph  # noqa: E402

from throughline.answer import AnswerConfig, ask  # noqa: E402
from throughline.answer.catalog import ArticleMeta, InMemoryCatalog  # noqa: E402
from throughline.answer.pipeline import (  # noqa: E402
    build_items,
    evidence_hash,
    parse_cutoff,
    trim_to_budget,
)
from throughline.llm.providers.fake import FakeProvider  # noqa: E402

from . import answer_support as sup  # noqa: E402

NOW = datetime(2023, 10, 7, tzinfo=UTC)
CATALOG = InMemoryCatalog(
    [
        ArticleMeta("https://a.test/1", "First", "The Wire", datetime(2023, 10, 1, tzinfo=UTC)),
        ArticleMeta("https://a.test/2", "Second", "The Verge", datetime(2023, 11, 1, tzinfo=UTC)),
    ]
)


def ev(n, kind, text, url=None, urls=None, rid=None):
    return ContextEvidence(
        n=n,
        kind=kind,
        id=rid or f"{kind}:{n}",
        text=text,
        source_id=url,
        source_ids=urls if urls is not None else ([url] if url else []),
    )


def entity(i, name):
    return Entity(id=i, type="Organization", name=name, created_at=NOW, updated_at=NOW)


def relation(rid, a, typ, b, when="2023-10-01T00:00:00+00:00"):
    return Relation(
        id=rid,
        revision=1,
        from_entity=a,
        type=typ,
        to_entity=b,
        created_at=NOW,
        is_current=True,
        event_time=datetime.fromisoformat(when),
    )


class StubGraph:
    def __init__(self, verdict="answerable", missing=(), result=None, boom=None):
        self.verdict, self.missing = verdict, list(missing)
        self.result = result or RetrievalResult(query="q", strategy="bfs", evidence=[])
        self.boom = boom
        self.calls = []

    async def check_answerable(self, question, **kw):
        self.calls.append(("answerable", question, kw))
        if self.boom and self.boom[0] == "answerable":
            raise self.boom[1]
        return SimpleNamespace(verdict=self.verdict, missing=self.missing)

    async def retrieve(self, question, **kw):
        self.calls.append(("retrieve", question, kw))
        if self.boom and self.boom[0] == "retrieve":
            raise self.boom[1]
        return self.result

    async def check_citations(self, answer, evidence):
        return selfgraph.check_citations(answer, evidence)


def run_ask(graph, provider=None, question="Who bought Beta Inc?", tmp_path=None, **kw):
    client, _ = sup.make_client(
        tmp_path, provider or FakeProvider(default="Insufficient information.")
    )
    return asyncio.run(
        ask(
            sup.USER, question, graph=graph, catalog=kw.pop("catalog", CATALOG), client=client, **kw
        )
    )


def result_with(evidence, relations=(), entities=()):
    return RetrievalResult(
        query="q",
        strategy="bfs",
        evidence=list(evidence),
        subgraph=Subgraph(entities=list(entities), relations=list(relations)),
    )


def test_empty_evidence_abstains_without_calling_the_model(tmp_path):
    provider = FakeProvider(default="never")
    graph = StubGraph(result=RetrievalResult(query="q", strategy="bfs", reason="no_seeds_matched"))
    ans = run_ask(graph, provider, tmp_path=tmp_path, answerable_gate=True)
    assert ans.state == "abstain" and provider.calls == [] and ans.cost.calls == 0
    assert ans.abstain["reason"] == "no_evidence" and "no_seeds_matched" in ans.abstain["note"]
    assert ans.answerable_verdict == "answerable" and ans.evidence_hash is None


@pytest.mark.parametrize("verdict", ["answerable", "partial", "uncertain"])
def test_partial_and_uncertain_continue_to_retrieval(tmp_path, verdict):
    ev1 = ev(1, "passage", "Acme Corp acquired Beta Inc.", "https://a.test/1")
    provider = FakeProvider(default="Acme Corp acquired Beta Inc [1].")
    ans = run_ask(
        StubGraph(verdict, result=result_with([ev1])),
        provider,
        tmp_path=tmp_path,
        answerable_gate=True,
    )
    assert ans.state == "answered" and ans.answerable_verdict == verdict
    assert len(provider.calls) == 1


def test_not_answerable_lists_missing_terms_and_closest_titles(tmp_path):
    ev1 = ev(1, "passage", "Something else entirely.", "https://a.test/1")
    graph = StubGraph("not_answerable", ["weather", "mars"], result=result_with([ev1]))
    provider = FakeProvider(default="never")
    ans = run_ask(graph, provider, tmp_path=tmp_path, answerable_gate=True)
    assert ans.state == "abstain" and provider.calls == []
    assert ans.abstain["missing"][:2] == ["weather", "mars"]
    assert ans.abstain["missing_terms"] == ans.abstain["missing"]
    assert ans.abstain["related"] == [
        {
            "title": "First",
            "outlet": "The Wire",
            "url": "https://a.test/1",
            "published_at": "2023-10-01T00:00:00+00:00",
        }
    ]
    assert ans.abstain["message"].startswith("Insufficient information")


def test_arguments_reach_check_answerable_and_retrieve(tmp_path):
    graph = StubGraph()
    cfg = AnswerConfig(depth=2, rerank="lexical", retrieval_budget_tokens=2500)
    run_ask(
        graph, tmp_path=tmp_path, as_of="2023-10-05", known_at="2023-12-01T00:00:00Z",
        k=7, retrieval_budget_tokens=2100, config=cfg, answerable_gate=True,
    )  # fmt: skip
    (_, _, a), (_, q, r) = graph.calls
    assert a == {"as_of": "2023-10-05", "known_at": "2023-12-01T00:00:00Z"}
    assert q == "Who bought Beta Inc?"
    assert r == {
        "numbered": True, "k": 7, "depth": 2, "budget_tokens": 2100, "as_of": "2023-10-05",
        "known_at": "2023-12-01T00:00:00Z", "rerank": "lexical",
    }  # fmt: skip


def test_defaults_come_from_the_config_file(tmp_path):
    graph = StubGraph()
    run_ask(graph, tmp_path=tmp_path)
    [(kind, _, r)] = graph.calls  # gate is off by default: check_answerable is not called
    assert kind == "retrieve"
    assert r["k"] == 20 and r["budget_tokens"] == 6000 and r["numbered"] is True
    assert r["rerank"] == "lexical"


def test_error_state_for_store_failures_and_empty_question(tmp_path):
    ans = run_ask(StubGraph(boom=("retrieve", selfgraph.StoreError("down"))), tmp_path=tmp_path)
    assert ans.state == "error" and ans.error.startswith("StoreError")
    ans = run_ask(
        StubGraph(boom=("answerable", OSError("socket closed"))),
        tmp_path=tmp_path,
        answerable_gate=True,
    )
    assert ans.state == "error" and "socket closed" not in ans.error
    ans = run_ask(StubGraph(), question="   ", tmp_path=tmp_path)
    assert ans.state == "error" and "empty" in ans.error


def test_programmer_errors_still_raise(tmp_path):
    with pytest.raises(TypeError):
        run_ask(StubGraph(boom=("retrieve", TypeError("bug"))), tmp_path=tmp_path)


def test_unknown_model_is_a_programmer_error(tmp_path):
    ev1 = ev(1, "passage", "Acme Corp acquired Beta Inc.", "https://a.test/1")
    with pytest.raises(ValueError):
        run_ask(StubGraph(result=result_with([ev1])), tmp_path=tmp_path, model="no-such-model")


def test_long_path_collapses_to_eight_nodes_and_keeps_the_full_list(tmp_path):
    names = [f"Entity {c}" for c in "ABCDEFGHIJKL"]
    ids = [f"organization:{c.lower()}" for c in "abcdefghijkl"]
    ents = [entity(i, n) for i, n in zip(ids, names, strict=True)]
    rels = [relation(f"relation:{k}", ids[k], "RELATED_TO", ids[k + 1]) for k in range(11)]
    evid = [ev(1, "passage", "Entity A met Entity L.", "https://a.test/1")]
    evid += [
        ev(2 + k, "relation", f"{names[k]} -[RELATED_TO]-> {names[k + 1]}", "https://a.test/1",
           rid=f"relation:{k}")
        for k in range(11)
    ]  # fmt: skip
    graph = StubGraph(result=result_with(evid, rels, ents))
    provider = FakeProvider(default="Yes, Entity A met Entity L [1].")
    ans = run_ask(graph, provider, "Did Entity A meet Entity L?", tmp_path,
                  config=AnswerConfig(context_budget_tokens=10_000))  # fmt: skip
    assert ans.state == "answered" and ans.citation_check.passed, ans.citation_check
    assert ans.path_truncated is True and len(ans.path) == 7 and len(ans.path_all) == 11
    assert ans.path[0].from_entity == "Entity A" and ans.path_all[-1].to_entity == "Entity L"
    assert all(h.sources == [1] for h in ans.path_all)
    d = ans.to_dict()
    assert d["path_truncated"] and len(d["path"]) == 7 and len(d["path_all"]) == 11


def test_path_is_empty_with_a_reason_when_nothing_links(tmp_path):
    evid = [ev(1, "passage", "Acme Corp acquired Beta Inc.", "https://a.test/1")]
    provider = FakeProvider(default="Acme Corp acquired Beta Inc [1].")
    ans = run_ask(StubGraph(result=result_with(evid)), provider, tmp_path=tmp_path)
    assert ans.state == "answered" and ans.path == [] and ans.path_all == []
    assert ans.path_reason and not ans.path_truncated


def test_build_items_filters_kinds_unattributed_and_after_cutoff():
    evid = [
        ev(1, "passage", "Late text", "https://a.test/2"),
        ev(2, "passage", "Early text", "https://a.test/1"),
        ev(3, "relation", "Acme -[X]-> Beta", urls=[]),  # no source, nothing to recover from
        ev(4, "relation", "Acme -[X]-> Beta", urls=["https://a.test/2", "https://a.test/1"]),
        ev(5, "entity", "Acme [Organization]", "https://a.test/1"),
    ]
    items, dropped = build_items(evid, CATALOG, ("passage", "relation"), parse_cutoff("2023-10-15"))
    assert [(i.n, i.url) for i in items] == [(2, "https://a.test/1"), (4, "https://a.test/1")]
    assert dropped == {"kind": 1, "unattributed": 1, "after_cutoff": 1}
    items, _ = build_items(evid, CATALOG, ("passage", "relation"), None)
    assert [i.n for i in items] == [1, 2, 4]  # no cutoff, nothing hidden by us


def test_unattributed_relation_is_recovered_from_a_retrieved_passage():
    evid = [
        ev(1, "passage", "Acme Corp acquired Beta Inc on Monday.", "https://a.test/1"),
        ev(2, "relation", "Acme Corp -[ACQUIRED]-> Beta Inc", urls=[]),
    ]
    items, dropped = build_items(evid, CATALOG, ("passage", "relation"), None)
    assert [(i.n, i.url, i.how) for i in items] == [
        (1, "https://a.test/1", "source_ids"),
        (2, "https://a.test/1", "endpoints"),
    ]
    assert dropped["unattributed"] == 0


def test_parse_cutoff_forms():
    assert parse_cutoff(None) is None
    assert parse_cutoff("2023-10-05") == datetime(2023, 10, 5, tzinfo=UTC)
    assert parse_cutoff("2023-10-05T12:00:00Z") == datetime(2023, 10, 5, 12, tzinfo=UTC)
    assert parse_cutoff("2023-06") == datetime(2023, 6, 1, tzinfo=UTC)
    assert parse_cutoff("2023") == datetime(2023, 1, 1, tzinfo=UTC)
    assert parse_cutoff(datetime(2023, 1, 1)) == datetime(2023, 1, 1, tzinfo=UTC)
    assert parse_cutoff("7d") is None


def test_trim_keeps_order_skips_what_does_not_fit_and_always_keeps_the_first():
    evid = [
        ev(1, "passage", "x" * 2000, "https://a.test/1"),
        ev(2, "passage", "y" * 2000, "https://a.test/1"),
        ev(3, "relation", "A -[X]-> B", "https://a.test/1"),
    ]
    items, _ = build_items(evid, CATALOG, ("passage", "relation"), None)
    assert [i.n for i in trim_to_budget(items, 700)] == [1, 3]
    assert [i.n for i in trim_to_budget(items, 10)] == [1]  # first item survives any budget
    assert [i.n for i in trim_to_budget(items, 10_000)] == [1, 2, 3]


def test_evidence_hash_ignores_numbering_and_order_but_not_text():
    a = ev(1, "passage", "One text", "https://a.test/1", rid="c1")
    b = ev(2, "relation", "A -[X]-> B", "https://a.test/1", rid="r1")
    i1, _ = build_items([a, b], CATALOG, ("passage", "relation"), None)
    renumbered = [b.model_copy(update={"n": 1}), a.model_copy(update={"n": 2})]
    i2, _ = build_items(renumbered, CATALOG, ("passage", "relation"), None)
    assert evidence_hash(i1) == evidence_hash(i2) and evidence_hash([]) is None
    changed, _ = build_items(
        [a.model_copy(update={"text": "One text!"}), b], CATALOG, ("passage", "relation"), None
    )
    assert evidence_hash(changed) != evidence_hash(i1)


def test_gate_on_via_config_runs_check_answerable_and_off_skips_it(tmp_path):
    graph = StubGraph()
    run_ask(graph, tmp_path=tmp_path, config=AnswerConfig(answerable_gate=True))
    assert [c[0] for c in graph.calls] == ["answerable", "retrieve"]
    graph = StubGraph("not_answerable")
    run_ask(graph, tmp_path=tmp_path)  # off: the verdict is never asked for
    assert [c[0] for c in graph.calls] == ["retrieve"]


def test_gate_default_comes_from_the_config_file():
    from throughline.answer import load_answer_config

    assert load_answer_config().answerable_gate is False
