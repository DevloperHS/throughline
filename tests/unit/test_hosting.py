"""Hosting pieces without HTTP: flags, demo quota math, per-key limiters, sessions, cache layers."""

from __future__ import annotations

import json
import logging
from datetime import datetime

import pytest

from throughline.api.settings import Settings
from throughline.db.repo import Repo
from throughline.hosting.clients import (
    ChargingProvider,
    ClientFactory,
    DemoQuota,
    DemoQuotaReached,
    KeyRequired,
    LayeredDiskCache,
)
from throughline.hosting.guard import IpRateLimiter, client_ip
from throughline.hosting.keys import (
    install_log_redaction,
    ip_hash,
    key_hash,
    redact,
    valid_key,
)
from throughline.hosting.sessions import SessionWorkspaces, workspace_id_for
from throughline.llm.cache import CacheEntry, DiskCache, cache_key
from throughline.llm.config import LLMConfig, ModelConfig, ProviderConfig
from throughline.llm.providers.fake import FakeProvider
from throughline.llm.types import RawResult
from throughline.workspaces import load_workspaces

KEY_A = "AIza" + "A" * 35
KEY_B = "AIza" + "B" * 35


class Clock:
    def __init__(self, start: str = "2026-12-15T10:00:00-08:00") -> None:
        self.now = datetime.fromisoformat(start).timestamp()

    def __call__(self) -> float:
        return self.now


def config(tmp_path, rpm: int = 3) -> LLMConfig:
    return LLMConfig(
        providers={"gemini": ProviderConfig("gemini", "KEY_ENV", "http://example.invalid")},
        models={
            "m1": ModelConfig("m1", "gemini", rpm=rpm, tpm=10**9, rpd=1000),
            "pin": ModelConfig("pin", "gemini", rpm=rpm, tpm=10**9, rpd=1000),
        },
        roles={"answer": ["m1"], "extraction": ["m1"]},
        pinned_model="pin",
        root=tmp_path,
    )


# --- flags --------------------------------------------------------------------------------
def test_settings_default_is_not_hosted():
    s = Settings.from_env({})
    assert not s.hosted and not s.hosted_like and s.demo_key is None
    assert s.effective_max_urls is None and s.effective_write_rate == 0
    assert s.effective_max_body == 4 * 1024 * 1024


def test_settings_hosted_env_sets_public_defaults():
    s = Settings.from_env(
        {
            "THROUGHLINE_HOSTED": "1",
            "THROUGHLINE_DEMO_KEY": "secret-demo-key-0123456789",
            "THROUGHLINE_DEMO_DAILY_CAP": "12",
        }
    )
    assert s.hosted and s.demo_key and s.demo_daily_cap == 12 and s.demo_ip_cap == 5
    assert s.effective_max_urls == 5 and s.effective_write_rate == 20
    assert s.effective_max_body == 256 * 1024
    assert "secret-demo-key" not in repr(s)  # a settings dump never shows the key


def test_settings_hosted_overrides():
    s = Settings.from_env(
        {"THROUGHLINE_HOSTED": "true", "THROUGHLINE_MAX_URLS": "2", "THROUGHLINE_WRITE_RATE": "7"}
    )
    assert s.effective_max_urls == 2 and s.effective_write_rate == 7


def test_hosted_registry_has_no_shared_writable_workspaces():
    from throughline.api.app import AppState

    ctx = AppState(Settings(hosted=True, db_path=":memory:"))
    assert set(ctx.registry) == {"builtin_multihop"}
    assert {"my", "demo"} <= set(load_workspaces())  # they still exist for a local run


# --- keys ---------------------------------------------------------------------------------
def test_key_format_and_hash_are_one_way():
    assert valid_key(KEY_A) and not valid_key("short") and not valid_key("a b" * 10)
    assert valid_key("AQ.Ab8" + "x" * 40 + "." + "y" * 8)  # newer keys contain dots
    assert not valid_key("x" * 20 + "\n")
    assert KEY_A not in key_hash(KEY_A) and key_hash(KEY_A) != key_hash(KEY_B)
    assert ip_hash("1.2.3.4", b"s1") != ip_hash("1.2.3.4", b"s2")


def test_redact_and_log_factory(caplog):
    assert KEY_A not in redact(f"failed with {KEY_A} twice")
    install_log_redaction()
    with caplog.at_level(logging.INFO):
        logging.getLogger("throughline.test").info("call used %s", KEY_A)
        logging.getLogger("throughline.test").info(f"call used {KEY_B}")
    assert KEY_A not in caplog.text and KEY_B not in caplog.text


def test_client_ip_uses_the_proxy_appended_entry():
    scope = {
        "headers": [(b"x-forwarded-for", b"6.6.6.6, 9.9.9.9")],
        "client": ("10.0.0.1", 1),
    }
    assert client_ip(scope, 1) == "9.9.9.9"  # the left entry is client-controlled
    assert client_ip(scope, 0) == "10.0.0.1"
    assert client_ip({"headers": [], "client": ("10.0.0.2", 1)}, 1) == "10.0.0.2"


# --- demo cap math ------------------------------------------------------------------------
def test_demo_quota_global_and_per_visitor_caps():
    q = DemoQuota(daily_cap=30, ip_cap=5, clock=Clock())
    for _ in range(5):
        q.charge("a")
    with pytest.raises(DemoQuotaReached) as err:
        q.charge("a")
    assert err.value.scope == "visitor"
    assert q.remaining("a") == 0 and q.remaining("b") == 5  # min(global 25, per visitor 5)
    for v in "bcdef":  # five visitors with 5 calls each, 30 in all with the first
        for _ in range(5):
            q.charge(v)
    assert q.status() == {"used": 30, "cap": 30, "per_visitor_cap": 5}
    with pytest.raises(DemoQuotaReached) as err:
        q.charge("g")
    assert err.value.scope == "global" and q.remaining("g") == 0


def test_demo_quota_resets_at_pacific_midnight():
    clock = Clock("2026-12-15T23:59:00-08:00")
    q = DemoQuota(daily_cap=1, ip_cap=1, clock=clock)
    q.charge("a")
    with pytest.raises(DemoQuotaReached):
        q.charge("a")
    clock.now += 120  # 00:01 Pacific the next day
    q.charge("a")
    assert q.status()["used"] == 1


def test_charging_provider_charges_before_the_call():
    q = DemoQuota(daily_cap=1, ip_cap=1, clock=Clock())
    fake = FakeProvider(default="ok")
    p = ChargingProvider(fake, q, "v")
    p.generate("m1", "p", 10, 0.0, None, None)
    with pytest.raises(DemoQuotaReached):
        p.generate("m1", "p", 10, 0.0, None, None)
    assert len(fake.calls) == 1  # the refused call never reached the provider


# --- limiters keyed per key ----------------------------------------------------------------
def make_factory(tmp_path, built, **kw) -> ClientFactory:
    def provider_factory(pcfg, key):
        built.append(key)
        return FakeProvider(default="ok")

    return ClientFactory(
        config(tmp_path),
        eval_root=tmp_path / "eval",
        local_root=tmp_path / "local",
        shipped_roots=[tmp_path / "demo"],
        provider_factory=provider_factory,
        clock=Clock(),
        **kw,
    )


def test_each_key_gets_its_own_client_limiter_and_meter(tmp_path):
    built: list[str] = []
    f = make_factory(tmp_path, built)
    a, b = f.for_key(KEY_A), f.for_key(KEY_B)
    assert a is not b and a.limiter is not b.limiter and a.meter is not b.meter
    assert f.for_key(KEY_A) is a and built == [KEY_A, KEY_B]  # built once per key
    for _ in range(3):  # key A uses its whole per-minute allowance
        a.limiter.acquire("m1", 10)
    assert a.limiter.usage("m1")["rpm_used"] == 3
    assert b.limiter.usage("m1")["rpm_used"] == 0  # B is untouched
    assert f.replay().limiter is not a.limiter and f.replay().limiter is not b.limiter


def test_per_key_state_is_keyed_by_hash_not_by_key(tmp_path):
    f = make_factory(tmp_path, [])
    f.for_key(KEY_A)
    dump = repr(f.__dict__) + repr(list(f._by_key))
    assert KEY_A not in dump  # the factory remembers a hash, never the key


def test_replay_client_refuses_a_live_call(tmp_path):
    f = make_factory(tmp_path, [])
    with pytest.raises(KeyRequired):
        f.replay().complete("anything", purpose="ask", max_tokens=10)
    assert f.replay().ledger.entries()[-1].status == "error"


def test_ip_rate_limiter_window_and_independence():
    clock = Clock()
    lim = IpRateLimiter(3, clock=clock)
    assert [lim.allow("a")[0] for _ in range(4)] == [True, True, True, False]
    assert lim.allow("b")[0] is True  # another visitor is unaffected
    clock.now += 61
    assert lim.allow("a")[0] is True
    assert IpRateLimiter(0).allow("a") == (True, 0)  # 0 turns it off


# --- cache layers -------------------------------------------------------------------------
def test_layered_cache_reads_shipped_replies_and_writes_only_locally(tmp_path):
    shipped = DiskCache(tmp_path / "x", tmp_path / "demo")
    key = cache_key("gemini", "m1", "p", {"max_tokens": 5})
    entry = CacheEntry("shipped reply", 1, 2, 0.1, "m1", "gemini")
    shipped.put("ask", key, entry, "local")
    cache = LayeredDiskCache(tmp_path / "eval", tmp_path / "local", [tmp_path / "demo"])
    assert cache.get("ask", key, None).text == "shipped reply"
    other = cache_key("gemini", "m1", "q", {"max_tokens": 5})
    cache.put("ask", other, entry)
    assert (tmp_path / "local" / f"{other}.json").is_file()
    assert not (tmp_path / "demo" / f"{other}.json").exists()
    assert cache.get("ask", "0" * 64, None) is None


# --- session workspaces -------------------------------------------------------------------
def make_sessions(tmp_path, clock, **kw):
    repo = Repo(tmp_path / "app.db")
    repo.init()
    registry: dict = {}
    return SessionWorkspaces(repo, registry, clock=clock, **kw), repo, registry


def test_session_workspace_is_private_and_stable(tmp_path):
    s, repo, reg = make_sessions(tmp_path, Clock())
    a, b = s.ensure("token-a" * 4), s.ensure("token-b" * 4)
    assert a.id != b.id and a.namespace == f"user_{a.id}" and not a.read_only
    assert s.ensure("token-a" * 4) is a and workspace_id_for("token-a" * 4) == a.id
    assert "token-a" not in a.id and repo.get_workspace(a.id) is not None


def test_idle_workspaces_are_deleted_after_24_hours(tmp_path):
    clock = Clock()
    s, repo, reg = make_sessions(tmp_path, clock, idle_seconds=24 * 3600)
    old, fresh = s.ensure("old" * 8), s.ensure("new" * 8)
    repo.insert_ask(old.id, "q?", None, {"x": 1})
    clock.now += 23 * 3600
    s.ensure("new" * 8)  # keeps the second one active
    assert s.sweep() == 0
    clock.now += 2 * 3600
    assert s.sweep() == 1
    assert old.id not in reg and fresh.id in reg
    assert repo.get_workspace(old.id) is None and repo.list_asks(old.id) == []


def test_workspace_cap_evicts_the_least_recently_used(tmp_path):
    clock = Clock()
    s, repo, reg = make_sessions(tmp_path, clock, max_workspaces=2)
    first = s.ensure("one" * 8)
    clock.now += 1
    s.ensure("two" * 8)
    clock.now += 1
    s.ensure("three" * 8)
    assert s.count() == 2 and first.id not in reg


def test_ask_rows_json_roundtrip_has_no_owner_leak(tmp_path):
    s, repo, _ = make_sessions(tmp_path, Clock())
    ws = s.ensure("tok" * 8)
    repo.insert_ask(ws.id, "q?", None, {"_owner": ws.id, "answer": "a"})
    assert json.loads(json.dumps(repo.list_asks(ws.id)[0].answer))["answer"] == "a"


def test_raw_result_is_what_providers_return():
    assert RawResult("t", 1, 2).tokens_in == 1


# --- first-start graph build --------------------------------------------------------------
def test_bootstrap_builds_once_and_restores_the_graph_path(tmp_path, monkeypatch):
    import os
    import sqlite3

    from throughline.hosting import bootstrap
    from throughline.ingest import builtin

    monkeypatch.setenv("THROUGHLINE_GRAPH_SQLITE_PATH", "/final/graph.sqlite")
    seen: dict = {}

    def fake_main(argv, client=None):
        seen["path"] = os.environ["THROUGHLINE_GRAPH_SQLITE_PATH"]
        conn = sqlite3.connect(seen["path"])
        conn.execute("create table t (x)")
        conn.commit()
        conn.close()
        summary = argv[argv.index("--summary") + 1]
        arts = {"total": 609, "written": 600, "unchanged": 6, "failed_extraction": 0}
        arts["write_errors"] = 3
        with open(summary, "w") as fh:
            json.dump(
                {
                    "articles": arts,
                    "relations": {"kept": 5},
                    "this_run": {"calls_uncached": 0},
                },
                fh,
            )
        return 1

    monkeypatch.setattr(builtin, "main", fake_main)
    info = bootstrap.build_builtin_graph(tmp_path)
    assert seen["path"].endswith("graph.building.sqlite")
    assert os.environ["THROUGHLINE_GRAPH_SQLITE_PATH"] == "/final/graph.sqlite"  # restored
    assert info["articles_written"] == 606 and info["write_errors"] == 3
    assert info["provider_calls"] == 0 and info["already_built"] is False
    assert (tmp_path / "graph.sqlite").is_file() and not list(tmp_path.glob("*building*"))
    again = bootstrap.build_builtin_graph(tmp_path)  # second start: nothing is rebuilt
    assert again["already_built"] is True


def test_the_offline_build_client_cannot_reach_a_provider():
    from throughline.hosting.bootstrap import offline_client
    from throughline.llm.types import LLMError

    client = offline_client()
    with pytest.raises(LLMError, match="offline build"):
        client.complete(
            "never cached " + "x" * 50,
            purpose="builtin_extract",
            role="extraction",
            max_tokens=10,
            cache_scope="committed",
        )


# --- graph baked into the image ----------------------------------------------------------
def _bake(path, text="baked"):
    path.mkdir(parents=True, exist_ok=True)
    (path / "graph.sqlite").write_text(text, encoding="utf-8")
    (path / "graph.ready.json").write_text(
        json.dumps({"articles_written": 606, "provider_calls": 0}), encoding="utf-8"
    )


def test_baked_graph_is_copied_when_the_data_dir_has_none(tmp_path):
    from throughline.hosting.bootstrap import install_baked_graph

    _bake(tmp_path / "baked")
    info = install_baked_graph(tmp_path / "data", tmp_path / "baked")
    assert info and info["from_baked"] is True and info["provider_calls"] == 0
    assert (tmp_path / "data" / "graph.sqlite").read_text(encoding="utf-8") == "baked"
    assert (tmp_path / "data" / "graph.ready.json").is_file()
    assert not list((tmp_path / "data").glob("*copying*"))


def test_a_graph_already_on_a_volume_wins_over_the_baked_one(tmp_path):
    from throughline.hosting.bootstrap import install_baked_graph

    _bake(tmp_path / "baked", "baked")
    _bake(tmp_path / "data", "volume")
    assert install_baked_graph(tmp_path / "data", tmp_path / "baked") is None
    assert (tmp_path / "data" / "graph.sqlite").read_text(encoding="utf-8") == "volume"


def test_no_baked_graph_means_nothing_is_copied(tmp_path):
    from throughline.hosting.bootstrap import install_baked_graph

    assert install_baked_graph(tmp_path / "data", tmp_path / "missing") is None
    (tmp_path / "half").mkdir()
    (tmp_path / "half" / "graph.sqlite").write_text("x", encoding="utf-8")  # no ready marker
    assert install_baked_graph(tmp_path / "data", tmp_path / "half") is None
    assert not (tmp_path / "data" / "graph.sqlite").exists()
