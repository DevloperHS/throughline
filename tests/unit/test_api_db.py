"""App database: schema, seeding and the repository functions, on tmp_path databases."""

from __future__ import annotations

import sqlite3

import pytest

from throughline.db.repo import Database, Repo
from throughline.workspaces import ReadOnlyWorkspaceError, load_workspaces

TABLES = {
    "workspace", "article", "job", "watch", "watch_check", "ask_history", "llm_call",
    "quota_day", "schema_version",
}  # fmt: skip


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "sub" / "app.db")
    r.init()
    r.seed_workspaces()
    return r


def test_schema_creates_every_table_and_version(tmp_path):
    db = Database(tmp_path / "a.db")
    db.init()
    db.init()  # idempotent
    with db.connect() as conn:
        names = {
            r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert TABLES <= names
    assert db.schema_version() == 2


def test_seed_is_idempotent_and_flags_read_only(repo):
    before = repo.list_workspaces()
    repo.seed_workspaces()
    after = repo.list_workspaces()
    assert before == after and {w.id for w in after} == set(load_workspaces())
    builtin = repo.get_workspace("builtin_multihop")
    mine = repo.get_workspace("my")
    assert (
        builtin.read_only and builtin.kind == "builtin" and builtin.namespace == "builtin_multihop"
    )
    assert not mine.read_only and mine.namespace == "user_my"


def test_reseed_keeps_user_date_range(repo):
    repo.update_workspace("my", min_published="2024-01-01", max_published="2024-02-01")
    repo.seed_workspaces()
    assert repo.get_workspace("my").min_published == "2024-01-01"


def test_article_roundtrip_unique_and_update(repo):
    mine = repo.get_workspace("my")
    aid = repo.insert_article(
        mine, source_url="https://x.test/a", title="A", body="text",
        published_at="2024-03-01T10:00:00",
        date_source="page",
    )  # fmt: skip
    row = repo.get_article(aid)
    assert row.title == "A" and row.status == "queued" and row.calls == 0 and row.body == "text"
    assert repo.get_article_by_url("my", "https://x.test/a").id == aid
    with pytest.raises(sqlite3.IntegrityError):
        repo.insert_article(mine, source_url="https://x.test/a")
    assert repo.update_article(aid, status="ready", calls=2, tokens_in=10, extraction_state="done")
    assert repo.count_articles("my") == 1 and repo.count_articles("my", None) == 1
    assert repo.list_articles("my", "ready")[0].extraction_state == "done"
    repo.refresh_user_range("my")
    ws = repo.get_workspace("my")
    assert ws.min_published == ws.max_published == "2024-03-01"
    assert repo.get_article(999) is None and not repo.update_article(999, status="x")


def test_read_only_workspace_rejects_articles(repo):
    with pytest.raises(ReadOnlyWorkspaceError):
        repo.insert_article(repo.get_workspace("builtin_multihop"), source_url="https://x.test/b")
    assert repo.count_articles("builtin_multihop", None) == 0


def test_job_watch_check_ask_quota_llm_call(repo):
    jid = repo.insert_job("my", "add_url", payload="{}")
    assert repo.get_job(jid).state == "queued"
    repo.update_job(jid, state="done")
    assert repo.list_jobs("my", "done")[0].updated_at

    wid = repo.insert_watch("my", "Will X happen?")
    assert repo.get_watch(wid).active
    repo.update_watch(wid, active=False)
    assert repo.list_watches("my", active_only=True) == [] and len(repo.list_watches("my")) == 1
    cid = repo.insert_watch_check(
        wid, verdict="yes", verdict_kind="yes_no", evidence_ids=[1, 2], changed=True
    )
    check = repo.get_watch_check(cid)
    assert check.evidence_ids == [1, 2] and check.changed and check.status == "checked"
    assert check.new_source_ids == [] and repo.list_watch_checks(wid) == [check]

    a1 = repo.insert_ask("my", "q1", None, {"state": "answered", "n": 1})
    a2 = repo.insert_ask("my", "q2", "2023-11-01", {"state": "abstain"})
    assert [r.id for r in repo.list_asks("my")] == [a2, a1]
    assert repo.get_ask(a1).answer == {"state": "answered", "n": 1}
    assert repo.list_asks("builtin_multihop") == [] and repo.get_ask(77) is None
    assert len(repo.list_asks("my", limit=1)) == 1

    q = repo.add_quota_calls("2026-12-15", 3, 500)
    q = repo.add_quota_calls("2026-12-15", 2, 500)
    assert (q.calls_used, q.cap) == (5, 500) and repo.list_quota_days()[0].day == "2026-12-15"

    repo.insert_llm_call(ts=1.0, model="m", cache_hit=True, status="ok")
    assert repo.list_llm_calls()[0].cache_hit is True


def test_connections_are_per_call_so_threads_work(repo):
    import concurrent.futures as cf

    with cf.ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(lambda i: repo.insert_ask("my", f"q{i}", None, {"i": i}), range(12)))
    assert len(set(ids)) == 12 and len(repo.list_asks("my", limit=100)) == 12


def test_demo_workspace_is_seeded_and_its_rows_do_not_mix_with_my(repo):
    demo = repo.get_workspace("demo")
    assert demo is not None and not demo.read_only and demo.namespace == "user_demo"
    repo.insert_article(
        load_workspaces()["my"], source_url="https://x.test/a", title="A", status="ready"
    )
    assert repo.count_articles("my") == 1
    assert repo.count_articles("demo") == 0
    assert repo.list_articles("demo") == []
