"""POST /api/brief and the print view, on a tmp SQLite app database (no LLM, no graph)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from throughline.api.app import create_app
from throughline.api.settings import Settings

DATA = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "brief_items.json").read_text("utf-8")
)


@pytest.fixture
def api(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "app.db")))
    with TestClient(app) as c:
        repo = app.state.ctx.repo
        ids = {}
        for i, key in ((0, "ok"), (1, "bad"), (2, "abstain")):
            it = DATA["items"][i]
            ids[key] = repo.insert_ask("my", it["question"], it["as_of"], it["answer"])
        w = repo.insert_watch("my", "Is Epsilon Corp still independent?")
        for ch in DATA["items"][3]["watch"]["checks"]:
            repo.insert_watch_check(
                w,
                checked_at=ch["checked_at"],
                known_at=ch["known_at"],
                verdict=ch["verdict"],
                verdict_kind=ch["verdict_kind"],
                answer_text=ch["answer_text"],
                evidence_ids=ch["evidence_ids"],
                changed=ch["changed"],
                new_source_ids=ch["new_source_ids"],
            )
        ids["watch"] = w
        yield c, ids, app


def test_post_brief_json(api):
    c, ids, _ = api
    r = c.post("/api/brief", json={"workspace_id": "my", "ask_ids": [ids["ok"], ids["abstain"]]})
    assert r.status_code == 200
    body = r.json()
    assert body["item_count"] == 2
    assert re.fullmatch(r"throughline-brief-my-\d{4}-\d\d-\d\d\.md", body["filename"])
    assert "Did Acme Corp acquire Beta Inc?" in body["markdown"]
    assert "The sources do not say" in body["markdown"]
    assert body["generated_at"][:10] in body["filename"]


def test_format_md_headers(api):
    c, ids, _ = api
    r = c.post("/api/brief?format=md", json={"workspace_id": "my", "ask_ids": [ids["ok"]]})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    cd = r.headers["content-disposition"]
    assert cd.startswith("attachment; filename=") and "throughline-brief-my-" in cd
    assert r.text.startswith("# Evidence brief")


def test_watch_change_and_failed_check_in_export(api):
    c, ids, _ = api
    body = {"workspace_id": "my", "ask_ids": [ids["bad"]], "watch_ids": [ids["watch"]]}
    md = c.post("/api/brief", json=body).json()["markdown"]
    assert "NOT verified" in md and "### Answer changed" in md
    assert "#### Caused by" in md and "https://news.example/eps-2" in md
    off = c.post("/api/brief", json={**body, "include_changes": False}).json()["markdown"]
    assert "Answer changed" not in off


def test_nothing_to_export_is_422(api):
    c, _, _ = api
    r = c.post("/api/brief", json={"workspace_id": "my"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "nothing_to_export"


def test_unknown_ids_are_404(api):
    c, ids, _ = api
    assert c.post("/api/brief", json={"workspace_id": "nope", "ask_ids": [1]}).status_code == 404
    assert c.post("/api/brief", json={"workspace_id": "my", "ask_ids": [999]}).status_code == 404
    assert c.post("/api/brief", json={"workspace_id": "my", "watch_ids": [999]}).status_code == 404
    other = c.post("/api/brief", json={"workspace_id": "builtin_multihop", "ask_ids": [ids["ok"]]})
    assert other.status_code == 404


def test_print_view(api):
    c, ids, _ = api
    r = c.get(f"/api/brief/print?workspace_id=my&ask_ids={ids['ok']},{ids['bad']}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "<h1>Evidence brief</h1>" in r.text and "page-break" in r.text
    assert c.get("/api/brief/print?workspace_id=my").status_code == 422
    assert c.get("/api/brief/print?workspace_id=my&ask_ids=x").status_code == 422
