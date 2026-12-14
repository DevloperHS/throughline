"""Quota, queue on cap, paste fallback, retry and the editable date (issues #18 and #19)."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("selfgraph")
pytest.importorskip("trafilatura")
pytest.importorskip("readability")

from throughline.graph import open_graph  # noqa: E402
from throughline.ingest import pipeline  # noqa: E402
from throughline.llm.providers.fake import FakeProvider  # noqa: E402

from . import sources_support as s  # noqa: E402

LONG = (
    "Acme Corp acquired Beta Inc in a deal announced on Monday. Ann Lee is the CEO of Acme Corp. "
    "The purchase price was not disclosed and regulators will review the transaction."
)


def relation_visible(env, as_of: str) -> bool:
    async def go():
        async with open_graph("user_my", config=env.cfg) as g:
            res = await g.retrieve("Who acquired Beta Inc", as_of=as_of, numbered=True)
            return any(e.kind == "relation" for e in (res.evidence or []))

    return asyncio.run(go())


# --- quota -------------------------------------------------------------------------------------
def test_cap_of_one_queues_the_second_then_resume_runs_it(tmp_path):
    e = s.build(tmp_path, cap=1, pack=1)
    with e.http:
        a, b = e.fetcher.add(1), e.fetcher.add(2)
        view = e.add(a, b)
        by = {r["source_url"]: r for r in view["articles"]}
        assert by[a]["status"] == "ready"
        assert by[b]["status"] == "quota_wait" and by[b]["fail_reason"] == "quota_reached"
        assert "Resumes after the reset" in by[b]["note"] and by[b]["can_retry"]
        q = e.http.get("/api/quota").json()
        assert q["calls_used"] == 1 and q["cap"] == 1 and q["remaining"] == 0
        assert q["queued"] == 1 and q["blocked_by"] == "daily_cap" and q["articles_remaining"] == 0
        assert len(e.provider.calls) == 1
        # Still capped: resume starts nothing.
        res = e.http.post("/api/workspaces/my/sources/resume")
        assert res.status_code == 202 and res.json() == {"job_id": None, "queued": 1}
        # The next day (cap raised here) the queued row runs, with no new fetch of its page.
        fetches = len(e.fetcher.calls)
        e.svc.meter.cap = 5
        res = e.http.post("/api/workspaces/my/sources/resume").json()
        assert res["queued"] == 1
        done = e.wait(res["job_id"])
        assert done["counts"] == {"ready": 1}
        assert len(e.provider.calls) == 2 and len(e.fetcher.calls) == fetches


def test_provider_daily_limit_queues_instead_of_failing(tmp_path):
    e = s.build(tmp_path, rpd=1, pack=1)
    with e.http:
        a, b = e.fetcher.add(1), e.fetcher.add(2)
        by = {r["source_url"]: r for r in e.add(a, b)["articles"]}
        assert by[b]["status"] == "quota_wait" and by[b]["fail_reason"] == "quota_reached"
        assert e.http.get("/api/quota").json()["blocked_by"] == "provider_quota"


def test_quota_shape_math_and_eval_calls_do_not_count(tmp_path):
    e = s.build(tmp_path, cap=10)
    with e.http:
        q = e.http.get("/api/quota").json()
        assert q["cap"] == 10 and q["calls_used"] == 0 and q["model"] == "m1"
        assert q["articles_remaining"] == 30 and q["pack_size"] == 3
        assert q["resets_at"].endswith("+00:00") and q["resets_at_ist"].endswith("+05:30")
        by_model = {m["model"]: m for m in q["models"]}
        assert set(by_model["m1"]) >= {"rpm", "tpm", "rpd", "eval_pinned"}
        assert by_model["m1"]["rpd"] == {"used": 0, "limit": 10**6, "remaining": 10**6}
        assert by_model["pin"]["eval_pinned"] is True
        # An eval call goes to the pinned model and never touches the ingestion counter.
        e.client.complete("hello", purpose="eval_answer", max_tokens=5)
        assert e.http.get("/api/quota").json()["calls_used"] == 0
        u = e.fetcher.add(1)
        e.add(u)
        q = e.http.get("/api/quota").json()
        assert q["calls_used"] == 1 and q["remaining"] == 9 and q["articles_remaining"] == 27
        assert {c.model for c in e.provider.calls if "ARTICLE" in c.prompt} == {"m1"}


def test_ingestion_never_falls_back_to_the_pinned_model(tmp_path):
    from throughline.llm.types import LLMError

    calls = []

    def always_down(call):
        calls.append(call.model)
        raise LLMError("down")

    e = s.build(tmp_path, provider=FakeProvider(responder=always_down))
    with e.http:
        row = e.add(e.fetcher.add(1))["articles"][0]
    assert row["status"] == "failed" and row["fail_reason"] == "llm_error"
    assert calls and set(calls) == {"m1"}


# --- paste, retry --------------------------------------------------------------------------------


@pytest.fixture
def env(tmp_path):
    e = s.build(tmp_path)
    with e.http:
        yield e


def test_text_item_is_added_with_user_date(env):
    res = env.post(
        text_items=[
            {"title": "My note", "text": LONG, "published_at": "2023-09-01", "outlet": "Me"}
        ]
    )
    assert res.status_code == 202
    row = env.wait(res.json()["job_id"])["articles"][0]
    assert row["status"] == "ready" and row["text_source"] == "pasted"
    assert row["source_url"].startswith("pasted:") and row["outlet"] == "Me"
    assert row["published_at"].startswith("2023-09-01") and row["date_source"] == "user"
    assert env.fetcher.calls == []


def test_failed_url_then_pasted_text_becomes_added(env):
    u = s.url(5)
    env.fetcher.pages[u] = s.bad_fetch(u, "blocked_or_paywalled")
    failed = env.add(u)["articles"][0]
    assert failed["status"] == "failed" and failed["can_paste"]
    res = env.post(text_items=[{"title": "Story 5", "text": LONG, "url": u}])
    row = env.wait(res.json()["job_id"])["articles"][0]
    assert row["article_id"] == failed["article_id"] and row["status"] == "ready"
    assert row["fail_reason"] is None and row["source_url"] == u
    assert row["date_source"] == "unknown_today" and row["date_warning"]
    assert len(env.rows()) == 1


def test_paste_through_patch_on_a_failed_row(env):
    u = s.url(6)
    env.fetcher.pages[u] = s.bad_fetch(u, "not_html")
    failed = env.add(u)["articles"][0]
    res = env.http.patch(f"/api/sources/{failed['article_id']}", json={"text": LONG, "title": "T"})
    assert res.status_code == 200
    out = env.wait(res.json()["job_id"])["articles"][0]
    assert out["status"] == "ready" and out["title"] == "T"
    short = env.http.patch(f"/api/sources/{failed['article_id']}", json={"text": "tiny"})
    assert short.status_code == 422 and short.json()["error"]["code"] == "text_too_short"


def test_short_pasted_text_fails_with_reason(env):
    res = env.post(text_items=[{"title": "x", "text": "too short"}])
    row = env.wait(res.json()["job_id"])["articles"][0]
    assert row["status"] == "failed" and row["fail_reason"] == "too_short"


def test_retry_reruns_once_and_succeeds(env):
    u = s.url(7)
    env.fetcher.pages[u] = s.bad_fetch(u, "timed_out")
    failed = env.add(u)["articles"][0]
    assert failed["fail_reason"] == "timed_out"
    env.fetcher.add(7)
    res = env.http.post(f"/api/sources/{failed['article_id']}/retry")
    assert res.status_code == 202 and res.json()["state"] == "queued"
    out = env.wait(res.json()["job_id"])["articles"][0]
    assert out["status"] == "ready" and env.fetcher.calls.count(u) == 2
    again = env.http.post(f"/api/sources/{failed['article_id']}/retry")
    assert again.status_code == 409 and again.json()["error"]["code"] == "not_retryable"
    assert env.http.post("/api/sources/999/retry").status_code == 404


def test_retry_after_model_error_does_not_fetch_again(tmp_path):
    state = {"down": True}

    def flaky(call):
        if state["down"]:
            raise __import__("throughline.llm.types", fromlist=["LLMError"]).LLMError("x")
        return s.good(call)

    e = s.build(tmp_path, provider=FakeProvider(responder=flaky))
    with e.http:
        u = e.fetcher.add(1)
        failed = e.add(u)["articles"][0]
        assert failed["fail_reason"] == "llm_error"
        state["down"] = False
        out = e.wait(e.http.post(f"/api/sources/{failed['article_id']}/retry").json()["job_id"])
        assert out["articles"][0]["status"] == "ready" and e.fetcher.calls == [u]


# --- editable date ---------------------------------------------------------------------------
def test_unknown_date_is_flagged_and_edit_redates_the_facts(env):
    u = env.fetcher.add(1, date=None)
    row = env.add(u)["articles"][0]
    assert row["date_source"] == "unknown_today" and row["date_warning"]
    # Dated today: not visible at an earlier as_of.
    assert relation_visible(env, "2023-10-01") is False
    res = env.http.patch(f"/api/sources/{row['article_id']}", json={"published_at": "2023-09-01"})
    assert res.status_code == 200
    out = res.json()
    assert out["date_source"] == "user" and out["published_at"].startswith("2023-09-01")
    assert out["date_warning"] is None and out["date_edit_pending_rewrite"] is False
    assert env.rows()[u]["published_at"].startswith("2023-09-01")
    assert relation_visible(env, "2023-10-01") is True
    assert relation_visible(env, "2023-08-01") is False
    ws = {w["id"]: w for w in env.http.get("/api/workspaces").json()}["my"]
    assert ws["min_published"] == "2023-09-01" and ws["max_published"] == "2023-09-01"
    assert len(env.provider.calls) == 1  # re-dating costs no model call


def test_date_edit_when_graph_rewrite_raises_is_reported_honestly(env, monkeypatch):
    u = env.fetcher.add(1, date=None)
    row = env.add(u)["articles"][0]

    async def boom(*a, **k):
        raise TypeError("'>' not supported between instances of 'datetime.datetime' and 'int'")

    real = pipeline.write_article
    monkeypatch.setattr(pipeline, "write_article", boom)
    res = env.http.patch(f"/api/sources/{row['article_id']}", json={"published_at": "2023-09-01"})
    out = res.json()
    assert res.status_code == 200 and out["published_at"].startswith("2023-09-01")
    assert out["date_edit_pending_rewrite"] is True and out["date_source"] == "user"
    assert relation_visible(env, "2023-10-01") is False  # the graph still holds the old date
    monkeypatch.setattr(pipeline, "write_article", real)
    fixed = env.http.post(f"/api/sources/{row['article_id']}/retry")
    assert fixed.status_code == 200 and fixed.json()["date_edit_pending_rewrite"] is False
    assert relation_visible(env, "2023-10-01") is True


def test_date_edit_validation(env):
    u = env.fetcher.add(1)
    row = env.add(u)["articles"][0]
    for bad in ("not a date", "2999-01-01", "1900-01-01"):
        res = env.http.patch(f"/api/sources/{row['article_id']}", json={"published_at": bad})
        assert res.status_code == 422 and res.json()["error"]["code"] == "invalid_date"
    res = env.http.patch(f"/api/sources/{row['article_id']}", json={})
    assert res.status_code == 422
    assert (
        env.http.patch("/api/sources/999", json={"published_at": "2023-01-01"}).status_code == 404
    )


def test_date_edit_on_failed_row_only_stores_it(env):
    u = s.url(9)
    env.fetcher.pages[u] = s.bad_fetch(u, "unreachable")
    row = env.add(u)["articles"][0]
    out = env.http.patch(f"/api/sources/{row['article_id']}", json={"published_at": "2023-09-01"})
    assert out.json()["date_source"] == "user" and out.json()["status"] == "failed"
