import pytest

pytest.importorskip("selfgraph")

from selfgraph import HydraDBStore, SQLiteStore  # noqa: E402

from throughline.graph.store import (  # noqa: E402
    GraphConfig,
    build_store,
    namespace_for_workspace,
    read_token,
    validate_namespace,
)


def test_namespace_names():
    assert namespace_for_workspace("builtin_multihop") == "builtin_multihop"
    assert namespace_for_workspace("Abc-123") == "user_abc_123"
    assert validate_namespace("user_x") == "user_x"
    for bad in ["", " x", "UPPER", "a b", "x" * 64, "../x"]:
        with pytest.raises(ValueError):
            validate_namespace(bad)
    with pytest.raises(ValueError):
        namespace_for_workspace("---")


def test_default_backend_is_sqlite(tmp_path):
    cfg = GraphConfig.from_env({})
    assert cfg.backend == "sqlite" and cfg.bolt_uri == "bolt://127.0.0.1:7687"
    store = build_store(GraphConfig(sqlite_path=str(tmp_path / "g.sqlite")))
    assert isinstance(store, SQLiteStore)


def test_env_overrides():
    cfg = GraphConfig.from_env(
        {"THROUGHLINE_GRAPH_BACKEND": "hydradb", "HYDRADB_BOLT_URI": "bolt://h:1"}
    )
    assert (cfg.backend, cfg.bolt_uri) == ("hydradb", "bolt://h:1")


def test_hydradb_store_is_built_without_connecting(tmp_path):
    token_file = tmp_path / "token"
    token_file.write_text("dummy-token\n")
    cfg = GraphConfig(backend="hydradb", bolt_uri="bolt://127.0.0.1:1", token_file=str(token_file))
    assert isinstance(build_store(cfg, env={}), HydraDBStore)
    assert read_token({"HYDRADB_TOKEN": "from-env"}, str(token_file)) == "from-env"
    assert read_token({}, str(token_file)) == "dummy-token"


def test_hydradb_without_token_fails_clearly(tmp_path):
    cfg = GraphConfig(backend="hydradb", token_file=str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="token"):
        build_store(cfg, env={})


def test_unknown_backend_rejected():
    with pytest.raises(ValueError):
        build_store(GraphConfig(), backend="nope")
