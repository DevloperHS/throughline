"""Add-sources pipeline through the HTTP API on SQLiteStore, fake provider, fake fetcher."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("selfgraph")
pytest.importorskip("trafilatura")
pytest.importorskip("readability")

from . import sources_support as s  # noqa: E402


@pytest.fixture
def env(tmp_path):
    e = s.build(tmp_path)
    with e.http:
        yield e


def test_three_urls_become_ready_with_cost_and_one_call(env):
    urls = [env.fetcher.add(n) for n in (1, 2, 3)]
    res = env.post(urls=urls)
    assert res.status_code == 202
    body = res.json()
    assert isinstance(body["job_id"], int) and len(body["articles"]) == 3
    assert body["articles"][0]["status"] in ("queued", "fetching", "extracting", "ready")
    view = env.wait(body["job_id"])
    assert view["counts"] == {"ready": 3} and view["state"] == "done"
    assert len(env.provider.calls) == 1  # 3 articles, one call
    rows = env.rows()
    for u in urls:
        r = rows[u]
        assert r["status"] == "ready" and r["fail_reason"] is None
        assert r["title"].startswith("Story") and r["outlet"] == "The Wire"
        assert r["published_at"].startswith("2023-10-07") and r["date_source"] == "page"
        assert r["date_warning"] is None and r["cost_usd"] == 0.0
        assert abs(r["calls"] - 1 / 3) < 0.05 and r["tokens_in"] > 0 and r["seconds"] >= 0
        assert r["stock_calls_estimate"] >= 4 and r["relations"] == 2
    listing = env.http.get("/api/workspaces/my/sources").json()
    assert listing["totals"]["articles"] == 3 and abs(listing["totals"]["calls"] - 1) < 0.01
    ws = {w["id"]: w for w in env.http.get("/api/workspaces").json()}["my"]
    assert ws["article_count"] == 3 and ws["min_published"] == "2023-10-07"


def test_seven_articles_use_three_calls(env):
    urls = [env.fetcher.add(n) for n in range(1, 8)]
    view = env.add(*urls)
    assert view["counts"] == {"ready": 7}
    assert len(env.provider.calls) == 3  # 3 + 3 + 1


def test_idempotent_rerun_makes_no_fetch_call_or_write(env):
    u = env.fetcher.add(1)
    env.add(u)
    fetches, calls = len(env.fetcher.calls), len(env.provider.calls)
    res = env.post(urls=[u, u + "?utm_source=x", u + "/"])
    body = res.json()
    assert res.status_code == 202 and len(body["articles"]) == 1
    assert body["articles"][0]["already_added"] is True
    env.wait(body["job_id"])
    assert len(env.fetcher.calls) == fetches and len(env.provider.calls) == calls
    assert env.rows()[u]["status"] == "ready"


def test_duplicate_content_under_another_url(env):
    a, url_b = env.fetcher.add(1), s.url(99)
    env.fetcher.pages[url_b] = s.ok_fetch(url_b, s.page(1))  # same text, other address
    view = env.add(a)
    assert view["counts"] == {"ready": 1}
    view = env.add(url_b)
    row = view["articles"][0]
    assert row["status"] == "duplicate" and row["fail_reason"] == "duplicate_content"
    assert "Story 1" in row["note"]
    assert len(env.provider.calls) == 1


@pytest.mark.parametrize(
    "reason",
    [
        "unreachable",
        "timed_out",
        "blocked_or_paywalled",
        "not_html",
        "too_large",
        "redirected_to_homepage",
        "http_error",
    ],
)
def test_each_fetch_failure_reason_has_plain_words(env, reason):
    u = s.url(50)
    env.fetcher.pages[u] = s.bad_fetch(u, reason)
    row = env.add(u)["articles"][0]
    assert row["status"] == "failed" and row["fail_reason"] == reason
    assert row["fail_message"] and row["retry_hint"] and row["can_retry"] and row["can_paste"]
    assert env.provider.calls == []


def test_extraction_failure_reasons(env):
    short, other = s.url(60), s.url(61)
    env.fetcher.pages[short] = s.ok_fetch(
        short, "<html><body><article><p>Too little text here.</p></article></body></html>"
    )
    spanish = "El gobierno anunció una nueva ley sobre la educación en el país. " * 30
    env.fetcher.pages[other] = s.ok_fetch(
        other, f"<html><body><article><p>{spanish}</p></article></body></html>"
    )
    rows = env.add(short, other)["articles"]
    assert {r["fail_reason"] for r in rows} == {"too_short", "non_english"}
    assert all(r["status"] == "failed" for r in rows)


def test_one_of_three_fails_two_are_added(env):
    good_a, good_b = env.fetcher.add(1), env.fetcher.add(2)
    bad = s.url(70)
    env.fetcher.pages[bad] = s.bad_fetch(bad, "blocked_or_paywalled")
    view = env.add(good_a, bad, good_b)
    assert view["counts"] == {"ready": 2, "failed": 1}
    assert len(env.provider.calls) == 1


def test_llm_failure_marks_failed_not_batch(tmp_path):
    from throughline.llm.providers.fake import FakeProvider

    def flaky(call):
        n = call.prompt.count("=== ARTICLE ")
        if n == 3:
            return "not json at all"  # whole pack unusable, then per article
        if "story 2" in call.prompt:
            return "still not json"
        return s.good(call)

    e = s.build(tmp_path, provider=FakeProvider(responder=flaky))
    with e.http:
        urls = [e.fetcher.add(n) for n in (1, 2, 3)]
        view = e.add(*urls)
    by = {r["source_url"]: r for r in view["articles"]}
    assert by[urls[1]]["status"] == "failed" and by[urls[1]]["fail_reason"] == "llm_error"
    assert by[urls[0]]["status"] == "ready" and by[urls[2]]["status"] == "ready"


def test_read_only_workspace_is_403(env):
    res = env.post("builtin_multihop", urls=["https://x.test/a"])
    assert res.status_code == 403 and res.json()["error"]["code"] == "workspace_read_only"
    assert env.provider.calls == []
    assert env.http.get("/api/workspaces/nope/sources").status_code == 404


def test_cap_of_25_and_empty_body_are_422(env):
    res = env.post(urls=[f"https://news.test/{i}" for i in range(26)])
    assert res.status_code == 422 and res.json()["error"]["code"] == "too_many_urls"
    res = env.post(urls=[f"https://news.test/{i}" for i in range(25)])
    assert res.status_code == 202
    res = env.post()
    assert res.status_code == 422 and res.json()["error"]["code"] == "no_sources"
    res = env.http.post("/api/workspaces/my/sources", json={"urls": "oops-secret"})
    assert res.status_code == 422 and "oops-secret" not in res.text


def test_invalid_url_row_fails_without_stopping_others(env):
    good_url = env.fetcher.add(1)
    view = env.add("ftp://x.test/a", "not a url", good_url)
    statuses = sorted(r["status"] for r in view["articles"])
    assert statuses == ["failed", "failed", "ready"]


def test_errors_never_leak_secrets_or_paths(tmp_path):
    from throughline.llm.providers.fake import FakeProvider

    def boom(call):
        raise RuntimeError("key sk-SECRET123 at C:\\Users\\me\\.env")

    e = s.build(tmp_path, provider=FakeProvider(responder=boom))
    with e.http:
        u = e.fetcher.add(1)
        view = e.add(u)
        text = json.dumps(view) + e.http.get("/api/workspaces/my/sources").text
    assert "SECRET123" not in text and "C:\\" not in text
    assert view["articles"][0]["fail_reason"] == "llm_error"


def test_job_unknown_is_404(env):
    assert env.http.get("/api/jobs/999").json()["error"]["code"] == "job_not_found"
