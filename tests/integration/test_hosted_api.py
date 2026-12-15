"""The hosted copy through its HTTP API: per-request keys, replay mode, caps, private sessions,
security headers, SSRF and size limits. SQLite graph, fake providers, no network."""

from __future__ import annotations

import json
import logging
import shutil
import threading
from pathlib import Path

import httpx
import pytest

pytest.importorskip("selfgraph")
from fastapi.testclient import TestClient  # noqa: E402

from throughline.api.app import create_app  # noqa: E402
from throughline.api.settings import Settings  # noqa: E402
from throughline.hosting.clients import gemini_provider_factory  # noqa: E402
from throughline.hosting.guard import CSP  # noqa: E402
from throughline.hosting.keys import install_log_redaction  # noqa: E402
from throughline.llm.config import LLMConfig, ModelConfig, ProviderConfig  # noqa: E402
from throughline.llm.types import LLMError, RawResult  # noqa: E402

from . import answer_support as sup  # noqa: E402

BUILTIN = "builtin_multihop"
QUESTION = "Who acquired Beta Inc?"
KEY_A = "AIza" + "a1" * 17 + "xyz"
KEY_B = "AIza" + "b2" * 17 + "xyz"
URL = "https://testserver"


class KeyedFake:
    """A provider that remembers which key it was built with and answers from the evidence."""

    name = "gemini"

    def __init__(self, key: str, calls: list, fail: bool = False) -> None:
        self.key, self.calls, self.fail = key, calls, fail

    def generate(self, model, prompt, max_tokens, temperature, json_schema, thinking):
        self.calls.append((self.key, prompt))
        if self.fail:
            raise LLMError(f"boom with {self.key}")
        n = sup.numbers_with(prompt, "acquired Beta Inc")
        return RawResult(
            f"Acme Corp acquired Beta Inc [{n[0]}]." if n else "Insufficient information.",
            100,
            10,
        )


def llm_config(root: Path) -> LLMConfig:
    big = {"rpm": 10_000, "tpm": 10**9, "rpd": 10**6}
    return LLMConfig(
        providers={"gemini": ProviderConfig("gemini", "KEY_ENV", "http://example.invalid")},
        models={
            "m1": ModelConfig("m1", "gemini", **big),
            "pin": ModelConfig("pin", "gemini", **big),
        },
        roles={"answer": ["m1"], "extraction": ["m1"]},
        pinned_model="pin",
        root=root,
    )


class Env:
    def __init__(self, tmp_path: Path, **overrides) -> None:
        self.tmp = tmp_path
        self.calls: list[tuple[str, str]] = []
        cfg = sup.graph_config(tmp_path)
        sup.run(sup.populate(cfg, sup.BUILTIN))
        base = {
            "db_path": str(tmp_path / "app.db"),
            "graph_backend": "sqlite",
            "graph_config": cfg,
            "hosted": True,
            "llm_config": llm_config(tmp_path),
            "llm_cache_dir": str(tmp_path / "llm"),
            "provider_factory": lambda pcfg, key: KeyedFake(key, self.calls),
            "catalog_factory": lambda ws: sup.catalog(),
            "write_rate_per_min": 1000,
        }
        self.settings = Settings(**{**base, **overrides})
        self.app = create_app(self.settings)

    def client(self) -> TestClient:
        return TestClient(self.app, base_url=URL, raise_server_exceptions=False)

    @staticmethod
    def ask(c: TestClient, ws: str = BUILTIN, q: str = QUESTION, key: str | None = None, **h):
        headers = {"X-Gemini-Key": key} if key else {}
        return c.post(f"/api/workspaces/{ws}/ask", json={"question": q}, headers={**headers, **h})

    @staticmethod
    def my_id(c: TestClient) -> str:
        return next(w["id"] for w in c.get("/api/workspaces").json() if w["kind"] == "user")


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    with e.client() as c:
        e.http = c
        yield e


# --- per-request key isolation ------------------------------------------------------------
def test_each_request_uses_only_its_own_key(env, monkeypatch):
    def forbidden():
        raise AssertionError("the process-wide client must not be touched")

    monkeypatch.setattr("throughline.llm.client.get_default_client", forbidden)
    ra = env.ask(env.http, key=KEY_A, q="Who acquired Beta Inc? (a)")
    rb = env.ask(env.http, key=KEY_B, q="Who acquired Beta Inc? (b)")
    assert ra.status_code == 200 and rb.status_code == 200
    assert [k for k, _ in env.calls] == [KEY_A, KEY_B]
    ra2 = env.ask(env.http, key=KEY_A, q="Which company bought Beta Inc? (a2)")
    assert ra2.status_code == 200 and env.calls[-1][0] == KEY_A


def test_concurrent_visitors_never_share_a_key(env):
    results: dict[str, list[int]] = {KEY_A: [], KEY_B: []}

    def worker(key: str, n: int) -> None:  # one client (one event loop), two threads
        for i in range(3):
            r = env.ask(env.http, key=key, q=f"Who acquired Beta Inc? {n}-{i}")
            results[key].append(r.status_code)

    threads = [threading.Thread(target=worker, args=(k, i)) for i, k in enumerate((KEY_A, KEY_B))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results == {KEY_A: [200] * 3, KEY_B: [200] * 3}
    assert {k for k, _ in env.calls} == {KEY_A, KEY_B} and len(env.calls) == 6
    assert sum(1 for k, _ in env.calls if k == KEY_A) == 3


def test_malformed_key_header_is_rejected_without_echo(env):
    for bad in ("short", "has space in it 0123456789", "x" * 300):
        r = env.ask(env.http, key=bad)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_key"
        assert bad not in r.text
    assert env.calls == []


def test_the_visitor_key_never_reaches_logs_responses_ledger_or_disk(tmp_path, caplog):
    """Real GeminiProvider over a mock transport, including a provider error that echoes the key."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("x-goog-api-key", ""))
        if len(seen) == 2:
            return httpx.Response(400, text=f"API key not valid: {KEY_A}")
        text = "Acme Corp acquired Beta Inc [1]."
        body = {
            "candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 9},
        }
        return httpx.Response(200, json=body)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    e = Env(tmp_path, provider_factory=gemini_provider_factory(http))
    install_log_redaction()
    caplog.set_level(logging.DEBUG)
    with e.client() as c:
        r1 = e.ask(c, key=KEY_A)
        r2 = e.ask(c, key=KEY_A, q="Another question about Beta Inc?")
        hist = c.get(f"/api/workspaces/{BUILTIN}/history").text
        health = c.get("/api/health").text
        quota = c.get("/api/quota").text
        client = e.app.state.ctx.factory.for_key(KEY_A)
        ledger = json.dumps([vars(x) for x in client.ledger.entries()])
    assert seen[0] == KEY_A  # the key was really used for the call
    assert r1.status_code == 200
    texts = [r1.text, r2.text, hist, health, quota, ledger, caplog.text]
    for t in texts:
        assert KEY_A not in t
    for f in list(tmp_path.rglob("*")):  # app database, graph, reply cache: nothing on disk
        if f.is_file():
            assert KEY_A.encode() not in f.read_bytes(), f


# --- limiters keyed per key ---------------------------------------------------------------
def test_rate_limiter_is_per_key(env):
    env.ask(env.http, key=KEY_A, q="Who acquired Beta Inc? one")
    env.ask(env.http, key=KEY_A, q="Who acquired Beta Inc? two")
    f = env.app.state.ctx.factory
    assert f.for_key(KEY_A).limiter.usage("m1")["rpd_used"] == 2
    assert f.for_key(KEY_B).limiter.usage("m1")["rpd_used"] == 0


# --- replay mode --------------------------------------------------------------------------
def make_demo_cache(env: Env) -> None:
    """What scripts/build_demo_cache.py does: ask once with a key, keep the stored replies."""
    assert env.ask(env.http, key=KEY_A).status_code == 200
    shipped = env.tmp / "cache" / "demo"
    shipped.mkdir(parents=True)
    for f in (env.tmp / "llm").glob("*.json"):
        shutil.copy(f, shipped / f.name)


def test_replay_mode_serves_the_example_with_zero_provider_calls(tmp_path):
    builder = Env(tmp_path / "build")
    with builder.client() as c:
        builder.http = c
        make_demo_cache(builder)
    shipped = tmp_path / "build" / "cache" / "demo"
    assert list(shipped.glob("*.json"))

    e = Env(tmp_path / "site", demo_cache_dir=str(shipped))  # no key, no demo key
    with e.client() as c:
        assert c.get("/api/health").json()["access"]["mode"] == "replay"
        r = e.ask(c)
        assert r.status_code == 200
        body = r.json()
        assert body["state"] == "answered" and "Acme Corp acquired Beta Inc" in body["answer"]
        assert body["cost"]["calls"] == 0 and body["cost"]["replayed"] is True
        assert body["cost"]["source"] == "Replayed answer from the shipped cache"
        assert e.calls == []  # not one provider was even constructed for a call
        assert body["sources"][0]["url"] == sup.URL_ACQ


def test_replay_mode_refuses_live_work_with_a_friendly_message(env):
    c = env.http
    r = env.ask(c, q="A question nobody cached about Acme?")
    assert r.status_code == 403 and r.json()["error"]["code"] == "key_required"
    assert "free Gemini key" in r.json()["error"]["message"]
    mine = env.my_id(c)
    for res in (
        c.post(f"/api/workspaces/{mine}/sources", json={"urls": ["https://news.test/a"]}),
        c.post(f"/api/workspaces/{mine}/sources", json={"text_items": [{"text": "x" * 200}]}),
        c.post(f"/api/workspaces/{mine}/sources/resume"),
        c.post(f"/api/workspaces/{mine}/watches", json={"question": "q?"}),
        c.post(f"/api/workspaces/{mine}/refresh"),
    ):
        assert res.status_code == 403 and res.json()["error"]["code"] == "key_required", res.text
    assert env.calls == []


# --- demo key and its caps ----------------------------------------------------------------
def test_demo_key_is_used_only_without_a_visitor_key_and_is_capped(tmp_path):
    e = Env(tmp_path, demo_key="DEMOKEY" + "0123456789abcdef", demo_daily_cap=2, demo_ip_cap=5)
    with e.client() as c:
        assert c.get("/api/health").json()["access"]["mode"] == "demo_key"
        assert e.ask(c, q="Who acquired Beta Inc? 1").status_code == 200
        assert e.ask(c, q="Who acquired Beta Inc? 2").status_code == 200
        third = e.ask(c, q="Who acquired Beta Inc? 3")
        assert third.status_code == 429
        err = third.json()["error"]
        assert err["code"] == "demo_quota_reached" and "free Gemini key" in err["message"]
        assert len(e.calls) == 2 and {k for k, _ in e.calls} == {"DEMOKEY0123456789abcdef"}
        # a visitor's own key is not limited by the demo quota
        assert e.ask(c, key=KEY_A, q="Who acquired Beta Inc? 4").status_code == 200
        assert e.calls[-1][0] == KEY_A
        status = c.get("/api/health").json()["access"]["demo_quota"]
        assert status == {"used": 2, "cap": 2, "per_visitor_cap": 5}


def test_demo_per_visitor_cap_is_per_forwarded_address(tmp_path):
    e = Env(tmp_path, demo_key="DEMOKEY" + "0123456789abcdef", demo_daily_cap=30, demo_ip_cap=2)

    def ask(c, n, ip):
        return e.ask(c, q=f"Who acquired Beta Inc? {n}", **{"X-Forwarded-For": ip})

    with e.client() as c:
        codes = [ask(c, n, "198.51.100.1").status_code for n in range(3)]
        other = ask(c, 9, "198.51.100.2").status_code
    assert codes == [200, 200, 429] and other == 200


def test_demo_calls_are_not_charged_for_cached_answers(tmp_path):
    e = Env(tmp_path, demo_key="DEMOKEY" + "0123456789abcdef", demo_daily_cap=1, demo_ip_cap=1)
    with e.client() as c:
        assert e.ask(c).status_code == 200
        assert e.ask(c).status_code == 200  # same prompt: cache hit, no charge, no 429
        assert len(e.calls) == 1


# --- private sessions ---------------------------------------------------------------------
def test_each_session_gets_its_own_workspace_and_cannot_see_others(env):
    a, b = env.client(), env.client()
    with a, b:
        ws_a, ws_b = env.my_id(a), env.my_id(b)
        assert ws_a != ws_b and env.my_id(a) == ws_a  # stable within a session
        listing = {w["id"] for w in b.get("/api/workspaces").json()}
        assert listing == {BUILTIN, ws_b}
        assert "my" not in listing and "demo" not in listing
        repo = env.app.state.ctx.repo
        repo.insert_article(
            env.app.state.ctx.registry[ws_a],
            source_url="https://news.test/private",
            title="Private to A",
            status="ready",
        )
        assert (
            a.get(f"/api/workspaces/{ws_a}/sources").json()["items"][0]["title"] == "Private to A"
        )
        assert b.get(f"/api/workspaces/{ws_b}/sources").json()["items"] == []
        for path in ("sources", "history", "watches"):
            assert b.get(f"/api/workspaces/{ws_a}/{path}").status_code == 404, path
        assert b.post(f"/api/workspaces/{ws_a}/ask", json={"question": "q?"}).status_code == 404
        aid = repo.list_articles(ws_a)[0].id
        assert (
            b.patch(f"/api/sources/{aid}", json={"published_at": "2023-01-01"}).status_code == 404
        )
        assert b.post(f"/api/sources/{aid}/retry").status_code == 404
        # the shared example workspaces of a local run are not reachable at all
        assert b.get("/api/workspaces/my/sources").status_code == 404
        assert b.get("/api/workspaces/demo/sources").status_code == 404
        assert b.post("/api/workspaces/my/ask", json={"question": "q?"}).status_code == 404


def test_asks_on_the_shared_builtin_workspace_stay_private_to_the_session(env):
    a, b = env.client(), env.client()
    with a, b:
        ra = env.ask(a, key=KEY_A)
        assert ra.status_code == 200
        ask_id = ra.json()["ask_id"]
        assert len(a.get(f"/api/workspaces/{BUILTIN}/history").json()["items"]) == 1
        assert a.get(f"/api/asks/{ask_id}").status_code == 200
        assert "_owner" not in a.get(f"/api/asks/{ask_id}").text
        assert b.get(f"/api/workspaces/{BUILTIN}/history").json()["items"] == []
        assert b.get(f"/api/asks/{ask_id}").status_code == 404
        brief = b.post("/api/brief?format=md", json={"workspace_id": BUILTIN, "ask_ids": [ask_id]})
        assert brief.status_code in (404, 422)


def test_builtin_workspace_has_no_watchlist_or_writes_on_the_hosted_copy(env):
    c = env.http
    assert c.get(f"/api/workspaces/{BUILTIN}/watches").json() == {"items": []}
    r = c.post(f"/api/workspaces/{BUILTIN}/watches", json={"question": "q?"}, headers={})
    assert r.status_code == 403
    r = c.post(f"/api/workspaces/{BUILTIN}/sources", json={"urls": ["https://news.test/a"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "workspace_read_only"


def test_a_visitor_without_a_cookie_cannot_reach_any_user_workspace(env):
    mine = env.my_id(env.http)
    fresh = TestClient(env.app, base_url=URL)
    assert fresh.get(f"/api/workspaces/{mine}/sources").status_code == 404


def test_session_cookie_flags(env):
    r = env.client().get("/api/workspaces")
    cookie = r.headers["set-cookie"]
    assert "tl_session=" in cookie and "HttpOnly" in cookie and "Secure" in cookie
    plain = TestClient(env.app).get("/api/workspaces")  # http: no Secure, so the browser keeps it
    assert (
        "Secure" not in plain.headers["set-cookie"]
        and "SameSite=Lax" in plain.headers["set-cookie"]
    )


# --- hardening ----------------------------------------------------------------------------
def test_security_headers_on_pages_api_and_errors(env):
    for path in ("/", "/api/health", "/api/nothing-here", "/styles.css"):
        r = env.http.get(path)
        assert r.headers["x-content-type-options"] == "nosniff", path
        assert r.headers["referrer-policy"] == "no-referrer", path
        csp = r.headers["content-security-policy"]
        assert csp == CSP and "default-src 'self'" in csp and "unsafe-inline" not in csp
        assert "unsafe-eval" not in csp and "'self'" in csp
    assert env.http.get("/api/health").headers["cache-control"] == "no-store"


def test_health_is_safe_on_the_hosted_copy(env):
    body = env.http.get("/api/health").json()
    assert body["hosted"] is True and body["provider"] == {"available": True, "mode": "replay"}
    text = json.dumps(body)
    for leak in ("ledger", "used_today", "tokens", str(env.tmp), "app.db", "graph.sqlite"):
        assert leak not in text, leak
    assert body["access"]["max_urls"] == 5


def test_body_size_limit_by_header_and_by_stream(env):
    c = env.http
    mine = env.my_id(c)
    big = {"text_items": [{"text": "x" * 300_000}]}
    r = c.post(f"/api/workspaces/{mine}/sources", json=big, headers={"X-Gemini-Key": KEY_A})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"

    def chunks():  # no Content-Length: counted as it streams
        for _ in range(40):
            yield b"x" * 10_000

    r = c.post(f"/api/workspaces/{mine}/sources", content=chunks(), headers={"X-Gemini-Key": KEY_A})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


def test_write_rate_limit_per_address(tmp_path):
    e = Env(tmp_path, write_rate_per_min=3)
    with e.client() as c:
        codes = [
            c.post("/api/workspaces/nope/ask", json={"question": "q?"}).status_code
            for _ in range(5)
        ]
        assert codes == [404, 404, 404, 429, 429]
        limited = c.post("/api/workspaces/nope/ask", json={"question": "q?"})
        assert (
            limited.json()["error"]["code"] == "rate_limited" and "retry-after" in limited.headers
        )
        assert c.get("/api/health").status_code == 200  # reads are not limited
        other = c.post(
            "/api/workspaces/nope/ask",
            json={"question": "q?"},
            headers={"X-Forwarded-For": "203.0.113.9"},
        )
        assert other.status_code == 404  # a different address has its own allowance


def test_at_most_five_sources_per_request_on_the_hosted_copy(env):
    c = env.http
    mine = env.my_id(c)
    r = c.post(
        f"/api/workspaces/{mine}/sources",
        json={"urls": [f"https://news.test/{i}" for i in range(6)]},
        headers={"X-Gemini-Key": KEY_A},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "too_many_urls"
    assert "at most 5" in r.json()["error"]["message"]


def test_max_urls_is_configurable(tmp_path):
    e = Env(tmp_path, max_urls=2)
    with e.client() as c:
        mine = e.my_id(c)
        r = c.post(
            f"/api/workspaces/{mine}/sources",
            json={"urls": [f"https://news.test/{i}" for i in range(3)]},
            headers={"X-Gemini-Key": KEY_A},
        )
        assert r.status_code == 422 and "at most 2" in r.json()["error"]["message"]


def test_ssrf_guard_still_blocks_private_addresses(env):
    c = env.http
    mine = env.my_id(c)
    bad = ["http://169.254.169.254/latest/meta-data", "http://127.0.0.1:7687/", "http://10.0.0.5/x"]
    r = c.post(
        f"/api/workspaces/{mine}/sources", json={"urls": bad}, headers={"X-Gemini-Key": KEY_A}
    )
    assert r.status_code == 202
    job = r.json()["job_id"]
    for _ in range(100):
        view = c.get(f"/api/jobs/{job}").json()
        if view["state"] in ("done", "failed"):
            break
        threading.Event().wait(0.05)
    items = c.get(f"/api/workspaces/{mine}/sources").json()["items"]
    assert len(items) == 3 and all(i["status"] == "failed" for i in items), items
    assert env.calls == []  # nothing was fetched, so nothing reached the model


def test_errors_never_contain_a_stack_trace(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail /srv/app.py line 3")

    monkeypatch.setattr("throughline.api.app.run_ask", boom)
    r = env.ask(env.http, key=KEY_A)
    assert r.status_code == 500 and "Traceback" not in r.text and "secret internal" not in r.text


def test_other_users_job_ids_are_not_readable(env):
    a, b = env.client(), env.client()
    with a, b:
        ws_a = env.my_id(a)
        repo = env.app.state.ctx.repo
        job = repo.insert_job(
            ws_a, "add_url", state="done", payload=json.dumps({"article_ids": []})
        )
        env.my_id(b)
        assert b.get(f"/api/jobs/{job}").status_code == 404
