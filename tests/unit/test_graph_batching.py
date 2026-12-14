import pytest

pytest.importorskip("selfgraph")

from throughline.graph.batching import (  # noqa: E402
    MAX_RELATIONS_PER_BATCH,
    require_filters,
    split_facts,
)


def facts(n_entities: int, n_relations: int) -> dict:
    return {
        "entities": [{"type": "Organization", "name": f"Org {i}"} for i in range(n_entities)],
        "relations": [
            {
                "from_entity": f"organization:org-{i}",
                "type": "ACQUIRED",
                "to_entity": f"organization:org-{i + 1}",
                "event_time": "2024-01-01",
            }
            for i in range(n_relations)
        ],
    }


def test_batches_stay_under_1000_relations_with_no_loss():
    payload = facts(2500, 2500)
    batches = split_facts(payload)
    rel_batches = [b for b in batches if "relations" in b]
    assert all(len(b["relations"]) < 1000 for b in rel_batches)
    assert len(rel_batches) == 3
    assert sum(len(b["relations"]) for b in rel_batches) == 2500
    assert sum(len(b.get("entities", [])) for b in batches) == 2500


def test_entities_come_before_relations():
    batches = split_facts(facts(1500, 1500))
    kinds = ["entities" if "entities" in b else "relations" for b in batches]
    assert kinds == sorted(kinds, key=lambda k: k != "entities")
    assert kinds[0] == "entities" and kinds[-1] == "relations"


def test_duplicates_are_dropped_not_lost():
    payload = facts(3, 2)
    payload["entities"] += [{"type": "Organization", "name": "org 1"}]  # same id as Org 1
    payload["relations"] += [dict(payload["relations"][0])]
    batches = split_facts(payload)
    assert sum(len(b.get("entities", [])) for b in batches) == 3
    assert sum(len(b.get("relations", [])) for b in batches) == 2


def test_byte_cap_splits_batches_and_oversize_row_is_rejected():
    big = "x" * 400_000
    payload = {
        "entities": [{"type": "Other", "name": f"n{i}", "properties": {"t": big}} for i in range(6)]
    }
    assert len(split_facts(payload)) >= 2
    with pytest.raises(ValueError):
        split_facts(
            {"entities": [{"type": "Other", "name": "huge", "properties": {"t": "y" * 2_200_000}}]}
        )


def test_limits_and_unknown_keys_are_validated():
    with pytest.raises(ValueError):
        split_facts({}, max_relations=1000)
    with pytest.raises(ValueError):
        split_facts({"preferences": []})
    assert MAX_RELATIONS_PER_BATCH == 999
    assert split_facts({}) == []


def test_empty_filter_guard():
    with pytest.raises(ValueError):
        require_filters()
    with pytest.raises(ValueError):
        require_filters(type=None, from_entity=None)
    with pytest.raises(ValueError):
        require_filters(type="  ")
    with pytest.raises(ValueError):
        require_filters(ids=[])
    assert require_filters(type="CEO_OF", from_entity=None) == {"type": "CEO_OF"}
