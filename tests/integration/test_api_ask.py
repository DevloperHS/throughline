"""API routes with a SQLite graph and the scripted fake provider (no network)."""

from __future__ import annotations

import json
import re

import pytest

pytest.importorskip("selfgraph")
from fastapi.testclient import TestClient  # noqa: E402

from throughline import __version__  # noqa: E402
from throughline.api.app import create_app  # noqa: E402
from throughline.api.settings import Settings  # noqa: E402
from throughline.llm.providers.fake import FakeProvider  # noqa: E402
from throughline.llm.types import LLMError  # noqa: E402
from throughline.workspaces import load_workspaces  # noqa: E402

from . import answer_support as sup  # noqa: E402

QUESTION = "Who acquired Beta Inc?"
MY = load_workspaces()["my"]


def good(call):
    n = sup.numbers_with(call.prompt, "acquired Beta Inc")[0]
    return f"Acme Corp acquired Beta Inc [{n}]."


@pytest.fixture
def parts(tmp_path):
    cfg = sup.graph_config(tmp_path)
    sup.run(sup.populate(cfg, MY))
    provider = FakeProvider(responder=good)
    client, ledger = sup.make_client(tmp_path, provider)
    settings = Settings(
        db_path=str(tmp_path / "app.db"),
        graph_backend="sqlite",
        graph_config=cfg,
        client=client,
        catalog_factory=lambda ws: sup.catalog(),
    )
    return settings, provider, ledger


@pytest.fixture
def api(parts):
    settings, provider, _ = parts
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        yield c, provider


def test_health_shape_and_provider_summary(api):
    c, _ = api
    body = c.get("/api/health").json()
    assert body["status"] == "ok" and body["degraded"] is False and body["version"] == __version__
    assert body["graph"]["backend"] == "sqlite" and body["provider"]["available"] is True
    assert {"calls", "p50_seconds"} <= set(body["provider"]["ledger"])
    assert body["provider"]["quota"][0]["cap"] > 0


def test_health_degraded_when_graph_unreachable(tmp_path, parts):
    settings, _, _ = parts

    def broken(ws):
        raise ConnectionError("bolt://secret-host refused")

    settings.graph_opener = broken
    with TestClient(create_app(settings)) as c:
        body = c.get("/api/health").json()
    assert body["degraded"] is True and body["status"] == "degraded"
    assert "secret-host" not in json.dumps(body)


def test_workspaces_list_and_examples(api):
    c, _ = api
    rows = {w["id"]: w for w in c.get("/api/workspaces").json()}
    assert set(rows) == {"builtin_multihop", "my", "demo"}
    b, m = rows["builtin_multihop"], rows["my"]
    assert b["read_only"] and b["kind"] == "builtin" and b["article_count"] > 0
    assert len(b["examples"]) == 4 and set(b["examples"][0]) == {"question", "question_type"}
    assert b["min_published"] and b["max_published"]
    assert not m["read_only"] and m["article_count"] == 0 and m["min_published"] is None
    assert "gold_answer" not in json.dumps(rows)


def test_ask_happy_path_stores_and_returns_card(api):
    c, provider = api
    res = c.post("/api/workspaces/my/ask", json={"question": f"  {QUESTION} "})
    assert res.status_code == 200
    body = res.json()
    assert body["state"] == "answered" and body["question"] == QUESTION
    assert isinstance(body["ask_id"], int) and body["workspace_id"] == "my"
    assert (
        body["sources"][0]["url"] == sup.URL_ACQ and body["sources"][0]["title"] == "Acme buys Beta"
    )
    assert re.search(r"\[\d+\]", body["answer"]) and body["citation_check"]["passed"]
    assert body["cost"]["spent_usd"] == 0.0 and len(provider.calls) == 1
    stored = c.get(f"/api/asks/{body['ask_id']}").json()
    assert stored["answer"]["answer"] == body["answer"] and stored["question"] == QUESTION


def test_ask_with_as_of_is_forwarded(api):
    c, _ = api
    res = c.post("/api/workspaces/my/ask", json={"question": QUESTION, "as_of": "2023-11-01"})
    assert res.status_code == 200 and res.json()["as_of"] == "2023-11-01"


@pytest.mark.parametrize("q", ["", "   ", "\n\t"])
def test_empty_question_is_422(api, q):
    c, provider = api
    res = c.post("/api/workspaces/my/ask", json={"question": q})
    assert res.status_code == 422 and res.json()["error"]["code"] == "empty_question"
    assert provider.calls == []


def test_missing_question_field_is_422_without_echo(api):
    c, _ = api
    res = c.post("/api/workspaces/my/ask", json={"as_of": "oops-secret"})
    assert res.status_code == 422 and res.json()["error"]["code"] == "invalid_request"
    assert "oops-secret" not in res.text


def test_unknown_workspace_is_404(api):
    c, provider = api
    res = c.post("/api/workspaces/nope/ask", json={"question": "hi?"})
    assert res.status_code == 404 and res.json()["error"]["code"] == "workspace_not_found"
    assert c.get("/api/workspaces/nope/history").status_code == 404
    assert c.get("/api/asks/12345").status_code == 404
    assert c.get("/api/nothing-here").json()["error"]["code"] == "not_found"
    assert provider.calls == []


@pytest.mark.parametrize(
    "bad", ["yesterday", "2023-13-01", "20231101", "2023-11", "2023-11-01T10:00"]
)
def test_as_of_must_be_an_iso_date(api, bad):
    c, provider = api
    res = c.post("/api/workspaces/my/ask", json={"question": "q?", "as_of": bad})
    assert res.status_code == 422 and res.json()["error"]["code"] == "invalid_as_of"
    assert provider.calls == []


def test_history_newest_first_and_replay_makes_no_calls(api, parts):
    c, provider = api
    _, _, ledger = parts
    ids = []
    for q in (
        "Who acquired Beta Inc?",
        "Who acquired Beta Inc? again",
        "Who is the CEO of Acme Corp?",
    ):
        ids.append(c.post("/api/workspaces/my/ask", json={"question": q}).json()["ask_id"])
    calls, ledger_n = len(provider.calls), len(ledger.entries())

    hist = c.get("/api/workspaces/my/history").json()
    assert [i["ask_id"] for i in hist["items"]] == ids[::-1]
    assert hist["items"][0]["answer"]["question"] == "Who is the CEO of Acme Corp?"
    assert hist["items"][-1]["answer"]["sources"]
    assert c.get(f"/api/asks/{ids[0]}").json()["answer"]["state"] in ("answered", "abstain")
    assert len(c.get("/api/workspaces/my/history?limit=2").json()["items"]) == 2
    assert len(c.get("/api/workspaces/my/history?session=true").json()["items"]) == 3
    assert c.get("/api/workspaces/builtin_multihop/history").json()["items"] == []
    assert len(provider.calls) == calls and len(ledger.entries()) == ledger_n


def test_pipeline_error_has_safe_shape_and_keeps_question(tmp_path, parts):
    settings, _, _ = parts
    secret = "AIzaSyDONOTLEAK"
    bad = FakeProvider([LLMError(f"provider said no key={secret}")] * 8)
    settings.client, _ = sup.make_client(tmp_path / "x", bad)
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        res = c.post("/api/workspaces/my/ask", json={"question": QUESTION})
        hist = c.get("/api/workspaces/my/history").json()
    assert res.status_code == 500
    err = res.json()["error"]
    assert err["code"] == "ask_failed" and err["question"] == QUESTION
    assert "try again" in err["message"].lower() and secret not in res.text
    assert hist["items"] == []  # a failed ask is not stored


def test_unexpected_exception_does_not_leak(tmp_path, parts):
    settings, _, _ = parts

    def boom(ws):
        raise RuntimeError("password=hunter2 at C:/secret/path.py line 3")

    settings.graph_opener = boom
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        res = c.post("/api/workspaces/my/ask", json={"question": QUESTION})
        other = c.get("/api/workspaces")  # the app still serves
    assert res.status_code == 500 and res.json()["error"]["question"] == QUESTION
    assert "hunter2" not in res.text and "Traceback" not in res.text and "secret" not in res.text
    assert other.status_code == 200


def test_user_workspace_uses_db_catalog(tmp_path, parts):
    settings, _, _ = parts
    settings.catalog_factory = None
    app = create_app(settings)
    repo = app.state.ctx.repo
    my = repo.get_workspace("my")
    for art, _ in sup.ARTICLES:
        repo.insert_article(
            my, source_url=art.url, title=art.title, outlet=art.outlet,
            published_at=art.published_at.isoformat(), status="ready",
        )  # fmt: skip
    with TestClient(app, raise_server_exceptions=False) as c:
        body = c.post("/api/workspaces/my/ask", json={"question": QUESTION}).json()
        ws = {w["id"]: w for w in c.get("/api/workspaces").json()}["my"]
    assert (
        body["sources"][0]["title"] == "Acme buys Beta"
        and body["sources"][0]["outlet"] == "TechCrunch"
    )
    assert ws["article_count"] == 2
    assert body["state"] == "answered"


def test_read_only_workspace_rejects_writes_and_has_no_user_rows(parts):
    settings, _, _ = parts
    app = create_app(settings)
    repo = app.state.ctx.repo
    from throughline.workspaces import ReadOnlyWorkspaceError

    with pytest.raises(ReadOnlyWorkspaceError):
        repo.insert_article(repo.get_workspace("builtin_multihop"), source_url="https://x.test/z")


def test_ask_concurrency_is_limited_by_semaphore(tmp_path, parts):
    import threading
    import time

    settings, _, _ = parts
    settings.max_concurrent_asks = 1
    state = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def slow(call):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        time.sleep(0.15)
        with lock:
            state["now"] -= 1
        return good(call)

    settings.client, _ = sup.make_client(tmp_path / "s", FakeProvider(responder=slow))
    import concurrent.futures as cf

    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        with cf.ThreadPoolExecutor(3) as pool:
            res = list(
                pool.map(
                    lambda _: c.post("/api/workspaces/my/ask", json={"question": QUESTION}),
                    range(3),
                )
            )
    assert [r.status_code for r in res] == [200, 200, 200] and state["peak"] == 1


def test_settings_from_env():
    s = Settings.from_env(
        {"THROUGHLINE_DB_PATH": "x.db", "THROUGHLINE_GRAPH_BACKEND": "HydraDB",
         "THROUGHLINE_MAX_CONCURRENT_ASKS": "3", "THROUGHLINE_EVAL": "1"}
    )  # fmt: skip
    assert (s.db_path, s.graph_backend, s.max_concurrent_asks, s.eval_enabled) == (
        "x.db", "hydradb", 3, True,
    )  # fmt: skip
    with pytest.raises(ValueError):
        Settings.from_env({"THROUGHLINE_GRAPH_BACKEND": "mongo"})
