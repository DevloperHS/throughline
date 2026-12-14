"""Graph store layer: SelfGraph schema, per-workspace namespaces and the store factory."""

from throughline.graph.batching import (
    make_entity_id,
    require_filters,
    split_facts,
)
from throughline.graph.schema import build_schema
from throughline.graph.store import GraphConfig, namespace_for_workspace, open_graph

__all__ = [
    "GraphConfig",
    "build_schema",
    "make_entity_id",
    "namespace_for_workspace",
    "open_graph",
    "require_filters",
    "split_facts",
]
