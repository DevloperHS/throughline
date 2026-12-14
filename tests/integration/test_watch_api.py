"""Watchlist end to end: SQLite graph, scripted fake provider, real routes (no network).

The headline flow: three articles say Sam Altman was fired, the watched question answers No, a
newer article says he is back, a refresh flips it to Yes and names that article as the cause.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("selfgraph")
from fastapi.testclient import TestClient  # noqa: E402

from throughline.answer.catalog import InMemoryCatalog  # noqa: E402
from throughline.api.app import create_app  # noqa: E402
from throughline.api.settings import Settings  # noqa: E402
from throughline.graph import open_graph  # noqa: E402
from throughline.graph.writer import write_article  # noqa: E402
from throughline.ingest.analyse import ArticleExtraction  # noqa: E402
from throughline.llm.providers.fake import FakeProvider  # noqa: E402
from throughline.workspaces import load_workspaces  # noqa: E402

from . import answer_support as sup  # noqa: E402

MY = load_workspaces()["my"]
Q = "Is Sam Altman the CEO of OpenAI?"
ALT = ("Sam Altman", "Person")
OAI = ("OpenAI", "Organization")
MIRA = ("Mira Murati", "Person")

U1 = "https://news.test/altman-out"
U2 = "https://news.test/board-rogue"
U3 = "https://news.test/meta-open"
UB = "https://news.test/altman-back"
UC = "https://news.test/filler"

SPECS = {
    U1: (
        "Sam Altman is out as OpenAI CEO",
        "2023-11-17T20:00:00",
        "OpenAI fired Sam Altman as chief executive on Friday. Mira Murati is interim CEO.",
        [
            sup.relation("CEO_OF", MIRA, OAI, "2023-11-17", "Mira Murati is interim CEO"),
        ],
    ),
    U2: (
        "How OpenAI fired Sam Altman",
        "2023-11-18T10:00:00",
        "The board of OpenAI removed Sam Altman and Greg Brockman left the company in protest.",
        [],
    ),
    U3: (
        "How the OpenAI fiasco could bolster Meta",
        "2023-11-21T10:00:00",
        "Meta may gain from the OpenAI turmoil as engineers look for a new employer.",
        [],
    ),
    UB: (
        "Sam Altman returns as OpenAI CEO",
        "2023-11-22T23:00:00",
        "Sam Altman returned as chief executive of OpenAI after a deal with the board.",
        [sup.relation("CEO_OF", ALT, OAI, "2023-11-22", "Sam Altman returned as chief executive")],
    ),
    UC: (
        "Reaction to the OpenAI chief executive news",
        "2023-11-23T08:00:00",
        "Commentators reacted to the OpenAI chief executive Sam Altman story with caution.",
        [],
    ),
}


def art(url):
    title, when, body, _ = SPECS[url]
    return sup.article(url, body, when, title, "TechCrunch")


def write(cfg, *urls):
    async def go():
        async with open_graph(MY.namespace, config=cfg) as g:
            for u in urls:
                a = art(u)
                await write_article(g, MY, a, ArticleExtraction(url=u, relations=SPECS[u][3]))

    sup.run(go())


def row(repo, url, ingested_at):
    a = art(url)
    repo.insert_article(
        MY,
        source_url=url,
        title=a.title,
        outlet=a.outlet,
        published_at=a.published_at.isoformat(),
        status="ready",
        ingested_at=ingested_at,
    )


def responder(call):
    p = call.prompt
    if "BROKEN" in p:
        raise RuntimeError("secret-key-123 exploded")
    back = sup.numbers_with(p, "returned as chief executive")
    if back:
        return f"Yes. Sam Altman returned as chief executive of OpenAI [{back[0]}]."
    gone = sup.numbers_with(p, "fired Sam Altman")
    if gone:
        return f"No. OpenAI fired Sam Altman as chief executive [{gone[0]}]."
    return "Insufficient information."


class Env:
    def __init__(self, tmp_path, *, max_watches=10, provider=None):
        self.tmp = tmp_path
        self.cfg = sup.graph_config(tmp_path)
        self.provider = provider or FakeProvider(responder=responder)
        self.client, self.ledger = sup.make_client(tmp_path, self.provider)
        self.catalog = InMemoryCatalog(art(u) for u in SPECS)
        self.max_watches = max_watches

    def settings(self):
        return Settings(
            db_path=str(self.tmp / "app.db"),
            graph_backend="sqlite",
            graph_config=self.cfg,
            client=self.client,
            catalog_factory=lambda ws: self.catalog,
            max_watches=self.max_watches,
        )

    def app(self):
        return TestClient(create_app(self.settings()), raise_server_exceptions=False)


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    write(e.cfg, U1, U2, U3)
    return e


def seed_rows(c):
    repo = c.app.state.ctx.repo
    for u in (U1, U2, U3):
        row(repo, u, "2023-11-21T12:00:00+00:00")
    return repo


def base(c):
    return "/api/workspaces/my"


def test_headline_flip_no_to_yes_names_the_cause(env):
    with env.app() as c:
        repo = seed_rows(c)
        made = c.post(base(c) + "/watches", json={"question": Q}).json()
        first = made["check"]
        assert first["verdict"] == "no" and first["verdict_kind"] == "yes_no"
        assert first["changed"] is False and first["status"] == "checked"
        assert first["evidence_ids"] and set(first["evidence_ids"]) <= {U1, U2, U3}
        stored_old = c.get(f"/api/watches/{made['watch_id']}/history").json()["checks"][0]
        calls_before = len(env.provider.calls)

        # nothing new yet: skipped, zero calls
        est = c.post(base(c) + "/refresh?dry_run=true").json()
        assert est["estimated_calls"] == 0 and est["nothing_new_since"] == first["checked_at"]
        skipped = c.post(base(c) + "/refresh").json()
        assert skipped["checked"] == 0 and skipped["checks"] == []
        assert len(env.provider.calls) == calls_before

        # the newer article arrives
        write(env.cfg, UB)
        row(repo, UB, "2023-11-30T00:00:00+00:00")
        est = c.post(base(c) + "/refresh?dry_run=true").json()
        assert est["watches"] == 1 and est["estimated_calls"] == 2
        assert est["nothing_new_since"] is None
        out = c.post(base(c) + "/refresh").json()
        assert (out["checked"], out["changed"], out["not_checked_quota"]) == (1, 1, 0)
        new = out["checks"][0]
        assert new["verdict"] == "yes" and new["changed"] is True
        assert new["new_source_ids"] == [UB]
        assert new["previous_check_id"] == first["check_id"]
        diff = new["diff"]
        assert diff["old"]["verdict"] == "no" and diff["new"]["verdict"] == "yes"
        assert [x["url"] for x in diff["caused_by"]] == [UB]
        cause = diff["caused_by"][0]
        assert cause["title"] == "Sam Altman returns as OpenAI CEO"
        assert cause["outlet"] == "TechCrunch" and cause["published_at"].startswith("2023-11-22")
        assert isinstance(cause["n"], int)
        assert "Sam Altman returns as OpenAI CEO" in diff["explanation"]
        assert diff["explanation"].startswith("The answer changed from 'no' to 'yes'")

        # the old answer is exactly what was stored, never regenerated
        hist = c.get(f"/api/watches/{made['watch_id']}/history").json()
        assert [k["verdict"] for k in hist["checks"]] == ["no", "yes"]
        assert hist["checks"][0] == stored_old
        flip = hist["checks"][1]
        assert flip["previous"]["answer_text"] == first["answer_text"]
        assert flip["previous"]["verdict"] == "no"
        assert "replaced the earlier one" in flip["superseded_note"]
        assert diff["old"]["answer"] == first["answer_text"]
        listing = c.get(base(c) + "/watches").json()["items"][0]
        assert listing["state"] == "changed" and listing["latest"]["verdict"] == "yes"

        # one more refresh with nothing new is free again
        n = len(env.provider.calls)
        again = c.post(base(c) + "/refresh").json()
        assert again["checked"] == 0 and len(env.provider.calls) == n

        # the brief can use the stored check
        brief = c.post(
            "/api/brief", json={"workspace_id": "my", "watch_ids": [made["watch_id"]]}
        ).json()
        assert "Sam Altman returns as OpenAI CEO" in brief["markdown"]


def test_old_state_can_be_read_again_with_known_at(env):
    with env.app() as c:
        repo = seed_rows(c)
        made = c.post(base(c) + "/watches", json={"question": Q}).json()
        write(env.cfg, UB)
        row(repo, UB, "2023-11-30T00:00:00+00:00")
        c.post(base(c) + "/refresh")
        svc = c.app.state.watch_service
        old = sup.run(svc.reread(MY, made["check"]["check_id"]))
    assert old is not None and old["state"] == "answered"
    assert old["answer"].startswith("No.")
    assert UB not in old["evidence_urls"]


def test_abstain_to_answer_is_a_change(env):
    # the question names nothing the graph knows yet, then an article arrives
    e = Env(env.tmp / "fresh")
    (env.tmp / "fresh").mkdir()
    with e.app() as c:
        repo = c.app.state.ctx.repo
        made = c.post(base(c) + "/watches", json={"question": Q}).json()
        assert made["check"]["verdict_kind"] == "abstain"
        assert made["check"]["verdict"] == "abstain"
        write(e.cfg, UB)
        row(repo, UB, "2023-11-30T00:00:00+00:00")
        out = c.post(base(c) + "/refresh").json()
        assert out["changed"] == 1
        new = out["checks"][0]
        assert new["verdict"] == "yes" and new["new_source_ids"] == [UB]
        assert "no answer" in new["diff"]["explanation"]
        assert new["diff"]["old"]["verdict_kind"] == "abstain"


def test_wording_only_change_is_not_flagged(env):
    answers = iter(["No, OpenAI fired Sam Altman as chief executive [{n}].", None])

    def wording(call):
        n = sup.numbers_with(call.prompt, "fired Sam Altman")[0]
        nxt = next(answers, None)
        if nxt is None:
            return f"No, he is not: OpenAI fired Sam Altman as chief executive [{n}]."
        return nxt.format(n=n)

    e = Env(env.tmp / "w", provider=FakeProvider(responder=wording))
    (env.tmp / "w").mkdir()
    write(e.cfg, U1, U2, U3)
    with e.app() as c:
        repo = seed_rows(c)
        made = c.post(base(c) + "/watches", json={"question": Q}).json()
        write(e.cfg, UC)
        row(repo, UC, "2023-11-30T00:00:00+00:00")
        out = c.post(base(c) + "/refresh").json()
        assert out["checked"] == 1 and out["changed"] == 0
        new = out["checks"][0]
        assert new["answer_text"] != made["check"]["answer_text"]
        assert new["verdict"] == "no" and new["changed"] is False
        assert new["new_source_ids"] == [] and "diff" not in new


KIND_TEXTS = {
    "yes_no": "No. OpenAI fired Sam Altman as chief executive [{n}].",
    "yes": "Yes. OpenAI fired Sam Altman as chief executive [{n}].",
    "entity": "Sam Altman [{n}].",
    "text": "OpenAI fired Sam Altman as chief executive after the board lost confidence [{n}].",
}


@pytest.mark.parametrize(
    ("first", "second"),
    [("yes_no", "entity"), ("entity", "yes_no"), ("text", "yes_no"), ("yes_no", "text")],
)
def test_kind_change_is_needs_review_not_a_change(env, first, second):
    answers = [KIND_TEXTS[first], KIND_TEXTS[second]]

    def kinds(call):
        n = sup.numbers_with(call.prompt, "fired Sam Altman")[0]
        later = "Commentators reacted" in call.prompt  # only after the new article arrives
        return answers[1 if later else 0].format(n=n)

    e = Env(env.tmp / "k", provider=FakeProvider(responder=kinds))
    (env.tmp / "k").mkdir()
    write(e.cfg, U1, U2, U3)
    with e.app() as c:
        repo = seed_rows(c)
        made = c.post(base(c) + "/watches", json={"question": Q}).json()
        assert made["check"]["status"] == "checked" and made["check"]["changed"] is False
        write(e.cfg, UC)
        row(repo, UC, "2023-11-30T00:00:00+00:00")
        out = c.post(base(c) + "/refresh").json()
        assert out["checked"] == 1 and out["changed"] == 0 and out["errors"] == 0
        new = out["checks"][0]
        assert new["status"] == "needs_review" and new["changed"] is False
        assert "compare the two answers yourself" in new["error"]
        assert "diff" not in new and new["new_source_ids"] == []
        items = c.get(base(c) + "/watches").json()["items"]
        assert items[0]["state"] == "needs_review"
        # the watch is not stuck: nothing new means no further call, and the row survives a restart
        again = c.post(base(c) + "/refresh").json()
        assert again["checked"] == 0
        hist = c.get(f"/api/watches/{made['watch_id']}/history").json()["checks"]
        assert [h["status"] for h in hist] == ["checked", "needs_review"]


def test_dry_run_math_and_quota_limited_partial_refresh(env):
    with env.app() as c:
        repo = seed_rows(c)
        for q in (Q, "Did OpenAI fire Sam Altman?", "Is Sam Altman at OpenAI?"):
            assert c.post(base(c) + "/watches", json={"question": q}).status_code == 200
        write(env.cfg, UB)
        row(repo, UB, "2023-11-30T00:00:00+00:00")
        est = c.post(base(c) + "/refresh?dry_run=true").json()
        assert (est["watches"], est["estimated_calls"]) == (3, 6)
        # quota for 3 requests: one watch (2 calls each) fits, two wait
        c.app.state.watch_service._remaining_calls = lambda: 3
        est = c.post(base(c) + "/refresh?dry_run=true").json()
        assert est["estimated_calls"] == 2 and est["not_checked_quota"] == 2
        n = len(env.provider.calls)
        out = c.post(base(c) + "/refresh").json()
        assert out["checked"] == 1 and out["not_checked_quota"] == 2
        assert [k["status"] for k in out["checks"]] == [
            "checked",
            "not_checked_quota",
            "not_checked_quota",
        ]
        assert len(env.provider.calls) - n <= 2
        items = c.get(base(c) + "/watches").json()["items"]
        assert [i["state"] for i in items].count("not_checked_yet") == 2
        # waiting rows are not stacked by a second refresh with no quota
        c.app.state.watch_service._remaining_calls = lambda: 0
        c.post(base(c) + "/refresh")
        h = c.get(f"/api/watches/{items[1]['watch_id']}/history").json()["checks"]
        assert [k["status"] for k in h] == ["checked", "not_checked_quota"]
        # quota is back: the waiting watches are checked, never reported as unchanged
        c.app.state.watch_service._remaining_calls = lambda: 100
        out = c.post(base(c) + "/refresh").json()
        assert out["checked"] == 2 and out["not_checked_quota"] == 0


def test_one_failing_watch_does_not_stop_the_rest(env):
    with env.app() as c:
        repo = seed_rows(c)
        c.post(base(c) + "/watches", json={"question": Q})
        broken = c.post(base(c) + "/watches", json={"question": "BROKEN question about OpenAI?"})
        assert broken.status_code == 200 and broken.json()["check"]["status"] == "error"
        write(env.cfg, UB)
        row(repo, UB, "2023-11-30T00:00:00+00:00")
        resp = c.post(base(c) + "/refresh")
        out = resp.json()
        assert out["checked"] == 1 and out["changed"] == 1 and out["errors"] == 1
        by_status = {k["status"]: k for k in out["checks"]}
        assert by_status["checked"]["verdict"] == "yes"
        bad = by_status["error"]
        assert bad["changed"] is False and bad["verdict"] is None
        assert "secret-key-123" not in resp.text and "RuntimeError" not in resp.text
        assert "secret-key-123" not in json.dumps(broken.json())
        # the failed watch is retried on the next refresh, not hidden as "no change"
        item = [
            i for i in c.get(base(c) + "/watches").json()["items"] if i["question"].startswith("BR")
        ][0]
        assert item["state"] == "not_checked_yet"
        assert c.post(base(c) + "/refresh?dry_run=true").json()["watches"] == 1


def test_watches_survive_a_restart_and_delete_keeps_history(env):
    with env.app() as c:
        seed_rows(c)
        made = c.post(base(c) + "/watches", json={"question": Q}).json()
        wid = made["watch_id"]
    with env.app() as c2:  # a new app instance on the same database file
        items = c2.get(base(c2) + "/watches").json()["items"]
        assert [i["watch_id"] for i in items] == [wid] and items[0]["active"] is True
        assert items[0]["latest"]["verdict"] == "no"
        assert c2.delete(f"{base(c2)}/watches/{wid}").status_code == 204
        items = c2.get(base(c2) + "/watches").json()["items"]
        assert items[0]["active"] is False
        hist = c2.get(f"/api/watches/{wid}/history").json()
        assert len(hist["checks"]) == 1 and hist["watch_id"] == wid
        assert c2.post(base(c2) + "/refresh?dry_run=true").json()["watches"] == 0
        assert c2.delete(f"{base(c2)}/watches/999").status_code == 404
        assert c2.get("/api/watches/999/history").status_code == 404


def test_max_watches_and_duplicates_and_validation(tmp_path):
    e = Env(tmp_path, max_watches=2)
    write(e.cfg, U1)
    with e.app() as c:
        a = c.post(base(c) + "/watches", json={"question": Q}).json()
        n = len(e.provider.calls)
        dup = c.post(base(c) + "/watches", json={"question": f"  {Q} "}).json()
        assert dup["watch_id"] == a["watch_id"] and dup["already_watching"] is True
        assert len(e.provider.calls) == n
        assert c.post(base(c) + "/watches", json={"question": "Second?"}).status_code == 200
        full = c.post(base(c) + "/watches", json={"question": "Third?"})
        assert full.status_code == 422 and full.json()["error"]["code"] == "too_many_watches"
        assert c.post(base(c) + "/watches", json={"question": "  "}).status_code == 422
        bad = c.post(base(c) + "/watches", json={"question": "X?", "as_of": "11/2023"})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_as_of"
        assert c.post("/api/workspaces/nope/watches", json={"question": "x"}).status_code == 404
        # stopping one frees a slot
        c.delete(f"{base(c)}/watches/{a['watch_id']}")
        assert c.post(base(c) + "/watches", json={"question": "Third?"}).status_code == 200


def test_route_shapes_match_the_contract(env):
    with env.app() as c:
        seed_rows(c)
        made = c.post(base(c) + "/watches", json={"question": Q}).json()
        assert set(made) == {"watch_id", "check"}
        required = {
            "check_id",
            "checked_at",
            "known_at",
            "verdict",
            "verdict_kind",
            "answer_text",
            "evidence_ids",
            "changed",
            "new_source_ids",
            "status",
        }
        assert required <= set(made["check"])
        item = c.get(base(c) + "/watches").json()["items"][0]
        assert {"watch_id", "question", "created_at", "active", "latest", "state"} <= set(item)
        assert item["state"] == "no_change"
        est = c.post(base(c) + "/refresh?dry_run=true").json()
        assert {"estimated_calls", "watches", "nothing_new_since"} <= set(est)
        out = c.post(base(c) + "/refresh").json()
        assert {"checked", "changed", "not_checked_quota", "checks"} <= set(out)
        hist = c.get(f"/api/watches/{made['watch_id']}/history").json()
        assert set(hist) >= {"watch_id", "checks"}


def test_as_of_validation_and_changed_since_as_of(env):
    with env.app() as c:
        write(env.cfg, UB)
        url = base(c) + "/ask"
        for bad in ("2023-13-01", "2023-1-1", "yesterday", "1800-01-01x"):
            r = c.post(url, json={"question": Q, "as_of": bad})
            assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_as_of"
        plain = c.post(url, json={"question": Q, "as_of": "2023-11-21"}).json()
        assert plain["changed_since_as_of"] is None and plain["newer_sources"] == []
        cmp_ = c.post(url, json={"question": Q, "as_of": "2023-11-21", "compare_now": True}).json()
        assert cmp_["verdict"]["value"] == "no" and cmp_["changed_since_as_of"] is True
        assert [s["url"] for s in cmp_["newer_sources"]] == [UB]
        assert UB not in cmp_["evidence_urls"]
        late = c.post(url, json={"question": Q, "as_of": "2023-12-31", "compare_now": True}).json()
        assert late["changed_since_as_of"] is False and late["newer_sources"] == []
        # the flag only means something with an as-of date
        now = c.post(url, json={"question": Q, "compare_now": True}).json()
        assert now["changed_since_as_of"] is None
        stored = c.get(f"/api/asks/{cmp_['ask_id']}").json()["answer"]
        assert stored["changed_since_as_of"] is True
