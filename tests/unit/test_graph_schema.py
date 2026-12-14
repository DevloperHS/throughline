import pytest

pytest.importorskip("selfgraph")

from selfgraph import entity_id  # noqa: E402

from throughline.graph.batching import make_entity_id  # noqa: E402
from throughline.graph.schema import (  # noqa: E402
    ENTITY_TYPES,
    RELATION_TYPES,
    SINGLE_VALUED,
    build_schema,
    schema_dict,
)


def test_schema_builds_with_all_types():
    schema = build_schema()
    assert [e.name for e in schema.entities] == list(ENTITY_TYPES)
    assert [r.type for r in schema.relations] == list(RELATION_TYPES)


def test_single_valued_relations_have_max_count_one():
    schema = build_schema()
    by_type = {r.type: r for r in schema.relations}
    assert by_type["CEO_OF"].to.max_count == 1
    assert by_type["WORKS_AT"].from_.max_count == 1
    assert by_type["ACQUIRED"].from_.max_count is None
    assert set(SINGLE_VALUED) <= set(RELATION_TYPES)


def test_wire_format_uses_from_key():
    assert "from" in schema_dict()["relations"][0] or "to" in schema_dict()["relations"][7]
    dumped = build_schema().model_dump(by_alias=True)
    assert "from" in dumped["relations"][0]


def test_entity_ids_drop_company_suffixes():
    assert make_entity_id("Organization", "Roundtrip Co") == "organization:roundtrip"
    assert make_entity_id("Person", "Tim Cook") == entity_id("Person", "Tim Cook")
    with pytest.raises(ValueError):
        make_entity_id("Person", "  ")
