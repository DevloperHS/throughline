"""Path building over cited relations (A-08)."""

from __future__ import annotations

from datetime import UTC, datetime

from throughline.answer.path import PathRelation, build_path, cited_numbers


def rel(rid, typ, a, b, when="2023-10-07", sources=(1,)):
    return PathRelation(
        id=rid,
        type=typ,
        from_id=a.lower().replace(" ", "-"),
        to_id=b.lower().replace(" ", "-"),
        from_name=a,
        to_name=b,
        event_time=datetime.fromisoformat(when).replace(tzinfo=UTC) if when else None,
        sources=tuple(sources),
    )


def test_single_hop_with_relation_date_and_sources():
    r = build_path(
        [rel("r1", "ACQUIRED", "Acme Corp", "Beta Inc", sources=(2, 1))],
        question="Who acquired Beta Inc?",
        answer="Acme Corp acquired Beta Inc [1].",
    )
    assert r.reason is None and not r.truncated
    [hop] = r.hops
    assert hop.to_dict() == {
        "from": "Beta Inc",
        "relation": "ACQUIRED",
        "date": "2023-10-07",
        "to": "Acme Corp",
        "sources": [1, 2],
        "reversed": True,  # walked against the relation's direction
    }


def test_two_hops_in_order_left_to_right():
    rels = [
        rel("r1", "ACQUIRED", "Acme Corp", "Beta Inc", "2023-10-07", (1,)),
        rel("r2", "CEO_OF", "Ann Lee", "Acme Corp", "2023-11-02", (2,)),
    ]
    r = build_path(rels, question="Who leads the buyer of Beta Inc?", answer="Ann Lee [2].")
    assert [(h.from_entity, h.relation, h.to_entity) for h in r.hops] == [
        ("Beta Inc", "ACQUIRED", "Acme Corp"),
        ("Acme Corp", "CEO_OF", "Ann Lee"),
    ]
    assert [h.date for h in r.hops] == ["2023-10-07", "2023-11-02"]
    assert [h.reversed for h in r.hops] == [True, True]


def test_path_over_eight_nodes_collapses_and_keeps_all():
    names = [f"Entity {c}" for c in "ABCDEFGHIJKL"]  # 12 nodes, 11 hops
    rels = [
        rel(f"r{i:02d}", "RELATED_TO", names[i], names[i + 1], f"2023-10-{i + 1:02d}", (1,))
        for i in range(len(names) - 1)
    ]
    r = build_path(rels, question="Is Entity A linked?", answer="Entity L [1].")
    assert r.truncated is True
    assert len(r.hops) == 7 and len(r.all_hops) == 11  # 8 nodes shown
    assert r.hops == r.all_hops[:7]
    assert r.hops[0].from_entity == "Entity A" and r.all_hops[-1].to_entity == "Entity L"


def test_exactly_eight_nodes_is_not_truncated():
    names = [f"Entity {c}" for c in "ABCDEFGH"]
    rels = [rel(f"r{i}", "RELATED_TO", names[i], names[i + 1]) for i in range(7)]
    r = build_path(rels, question="Entity A?", answer="Entity H [1]")
    assert not r.truncated and len(r.hops) == 7 == len(r.all_hops)


def test_shortest_chain_wins_and_ties_are_deterministic():
    rels = [
        rel("r1", "X", "Start Co", "Mid One"),
        rel("r2", "X", "Mid One", "End Co"),
        rel("r3", "X", "Start Co", "End Co"),  # direct
        rel("r4", "X", "Start Co", "Mid Two"),
        rel("r5", "X", "Mid Two", "End Co"),
    ]
    a = build_path(rels, question="start co", answer="end co")
    b = build_path(list(reversed(rels)), question="start co", answer="end co")
    assert len(a.hops) == 1 and a.hops == b.hops


def test_empty_with_reason_never_invents_hops():
    assert build_path([], question="q", answer="a").reason
    only = [rel("r1", "ACQUIRED", "Acme Corp", "Beta Inc")]
    r = build_path(only, question="What about Gamma?", answer="Acme Corp")
    assert r.hops == [] and "question" in r.reason
    r = build_path(only, question="Who bought Beta Inc?", answer="Nobody known.")
    assert r.hops == [] and "answer" in r.reason
    disconnected = [
        rel("r1", "X", "Acme Corp", "Beta Inc"),
        rel("r2", "X", "Gamma Ltd", "Delta Ltd"),
    ]
    r = build_path(disconnected, question="Acme Corp?", answer="Delta Ltd")
    assert r.hops == [] and r.all_hops == [] and "no chain" in r.reason


def test_name_match_is_whole_word_and_case_blind():
    only = [rel("r1", "ACQUIRED", "Acme", "Beta")]
    r = build_path(only, question="Did Acmeville buy anything?", answer="Beta")
    assert r.hops == []  # "Acme" is not a word of "Acmeville"
    r = build_path(only, question="Did ACME buy anything?", answer="beta")
    assert len(r.hops) == 1


def test_missing_date_is_none():
    r = build_path(
        [rel("r1", "X", "Acme Corp", "Beta Inc", when=None)],
        question="Acme Corp",
        answer="Beta Inc",
    )
    assert r.hops[0].date is None


def test_cited_numbers():
    assert cited_numbers("A [1]. B [2, 3]; C [1][4] D [ 5 ].") == [1, 2, 3, 4, 5]
    assert cited_numbers("No citations here.") == []
    assert cited_numbers("[x] [] [1a]") == []
