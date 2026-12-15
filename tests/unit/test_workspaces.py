import shutil
import textwrap
from datetime import date
from pathlib import Path

import pytest

import throughline.workspaces as wsmod
from throughline.graph.store import namespace_for_workspace, validate_namespace
from throughline.workspaces import (
    BUILTIN_ID,
    USER_ID,
    ReadOnlyWorkspaceError,
    load_workspaces,
    require_writable,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """Config pointing at the small fixture corpus in a temp ROOT, no real raw data."""
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    shutil.copy(FIXTURES / "corpus_small.json", raw / "corpus.json")
    monkeypatch.setattr(wsmod, "ROOT", tmp_path)
    cfg = tmp_path / "workspaces.toml"
    cfg.write_text(
        textwrap.dedent(
            """
            [dataset]
            raw_dir = "data/raw"
            [dataset.files.corpus]
            name = "corpus.json"

            [[workspace]]
            id = "builtin_multihop"
            name = "MultiHop-RAG news (built-in)"
            kind = "builtin"
            read_only = true
            [workspace.cached]
            article_count = 609
            min_published = "2000-01-01"
            max_published = "2000-12-31"

            [[workspace.examples.questions]]
            query_index = 1
            question_type = "comparison_query"
            question = "Q?"
            gold_answer = "Yes"

            [[workspace]]
            id = "my"
            name = "My workspace"
            kind = "user"
            read_only = false
            """
        ),
        encoding="utf-8",
    )
    return cfg, tmp_path


def test_builtin_values_are_computed_from_the_corpus(registry):
    cfg, _ = registry
    b = load_workspaces(cfg)[BUILTIN_ID]
    assert b.article_count == 11  # from the fixture, not the 609 cached in config
    assert (b.min_published, b.max_published) == (date(2023, 9, 26), date(2023, 12, 25))
    assert b.verified
    assert b.read_only and b.kind == "builtin"
    assert b.name == "MultiHop-RAG news (built-in)"
    assert len(b.examples) == 1


def test_builtin_falls_back_to_cache_and_is_unverified(registry):
    cfg, root = registry
    (root / "data" / "raw" / "corpus.json").unlink()
    b = load_workspaces(cfg)[BUILTIN_ID]
    assert not b.verified
    assert b.article_count == 609
    assert (b.min_published, b.max_published) == (date(2000, 1, 1), date(2000, 12, 31))


def test_user_workspace_is_empty_and_writable(registry):
    cfg, _ = registry
    reg = load_workspaces(cfg)
    u = reg[USER_ID]
    assert u.kind == "user" and not u.read_only
    assert u.article_count == 0
    assert u.min_published is None and u.max_published is None
    assert u.examples == ()
    assert u.namespace == namespace_for_workspace("my") == "user_my"
    assert list(reg) == [BUILTIN_ID, USER_ID]


def test_namespaces_are_valid_and_distinct(registry):
    cfg, _ = registry
    reg = load_workspaces(cfg)
    for ws in reg.values():
        assert validate_namespace(ws.namespace) == ws.namespace
    assert reg[BUILTIN_ID].namespace == "builtin_multihop"
    assert reg[BUILTIN_ID].namespace != reg[USER_ID].namespace


def test_require_writable_guard(registry):
    cfg, _ = registry
    reg = load_workspaces(cfg)
    assert require_writable(reg[USER_ID]) is reg[USER_ID]
    with pytest.raises(ReadOnlyWorkspaceError, match="builtin_multihop"):
        require_writable(reg[BUILTIN_ID])


def test_duplicate_workspace_id_rejected(tmp_path):
    cfg = tmp_path / "w.toml"
    cfg.write_text(
        '[[workspace]]\nid="my"\nname="a"\nkind="user"\n[[workspace]]\nid="my"\nname="b"\nkind="user"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_workspaces(cfg)


def test_real_config_loads_with_four_builtin_examples():
    reg = load_workspaces()
    b = reg[BUILTIN_ID]
    assert b.read_only and b.namespace == "builtin_multihop"
    assert [e.question_type for e in b.examples] == [
        "inference_query",
        "comparison_query",
        "story_query",
        "unanswerable_query",
    ]
    assert reg[USER_ID].examples == ()


def test_demo_workspace_is_writable_and_independent_from_my():
    reg = load_workspaces()
    demo, mine = reg["demo"], reg[USER_ID]
    assert demo.kind == "user" and not demo.read_only and demo.name == "Demo workspace"
    assert demo.namespace == namespace_for_workspace("demo") == "user_demo"
    assert demo.namespace != mine.namespace
    assert demo.article_count == 0 and demo.examples == ()
    assert require_writable(demo) is demo
