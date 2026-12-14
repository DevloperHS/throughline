"""GET /api/benchmark reads the committed results only; no model, no graph (D-150)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from throughline.api.app import create_app
from throughline.api.errors import ApiError
from throughline.api.routes_benchmark import load_benchmark
from throughline.api.settings import Settings


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "app.db")))
    with TestClient(app) as c:
        yield c


def test_benchmark_route_returns_table_and_honesty_note(client):
    r = client.get("/api/benchmark")
    assert r.status_code == 200
    d = r.json()
    systems = {(row["system"], row["slice"]) for row in d["rows"]}
    assert ("graph", "overall") in systems and ("vector", "overall") in systems
    assert {row["slice"] for row in d["rows"]} >= {
        "comparison_query",
        "inference_query",
        "temporal_query",
        "null_query",
    }
    graph = next(x for x in d["rows"] if x["system"] == "graph" and x["slice"] == "overall")
    assert graph["correct"] <= graph["n"] and 0 <= graph["accuracy"] <= 1
    assert graph["wilson_lo"] <= graph["accuracy"] <= graph["wilson_hi"]
    note = d["honesty_note"]
    assert "not a claim" in note and "not statistically significant" in note
    assert d["paired_n"] < d["questions"]  # the partial run is stated, not hidden
    assert "gold" not in json.dumps(d).lower()


def test_benchmark_is_read_only(client):
    assert client.post("/api/benchmark", json={}).status_code == 405
    assert client.delete("/api/benchmark").status_code == 405


def test_benchmark_matches_the_csv(client):
    d = client.get("/api/benchmark").json()
    first = d["rows"][0]
    assert (first["system"], first["slice"]) == ("graph", "overall")  # overall first, graph first


def test_missing_results_is_a_plain_404(tmp_path):
    with pytest.raises(ApiError) as e:
        load_benchmark(tmp_path)
    assert e.value.status == 404 and e.value.code == "benchmark_not_found"


def test_load_benchmark_from_a_small_directory(tmp_path):
    (tmp_path / "summary.csv").write_text(
        "system,slice,n,correct,accuracy,wilson_lo,wilson_hi,not_run,abstain_rate,"
        "tokens_in_mean,wall_p50,wall_p95\n"
        "vector,overall,10,4,0.4,0.17,0.69,2,0.5,100,1.5,3.0\n"
        "graph,overall,10,6,0.6,0.31,0.83,2,0.5,100,2.5,4.0\n",
        encoding="utf-8",
    )
    (tmp_path / "settings.json").write_text(
        json.dumps(
            {
                "model": "m",
                "mode": "sample",
                "date": "2026-01-01",
                "questions": 20,
                "paired_n": 10,
                "not_run": {"graph": 2, "vector": 2},
                "paired_overall": {"graph_correct": 6, "vector_correct": 4, "p_value": 0.5},
            }
        ),
        encoding="utf-8",
    )
    d = load_benchmark(tmp_path)
    assert [r["system"] for r in d["rows"]] == ["graph", "vector"]
    assert "10 of 20" in d["honesty_note"] and "p = 0.50" in d["honesty_note"]


def test_question_over_500_characters_is_rejected_before_any_work(client):
    r = client.post("/api/workspaces/my/ask", json={"question": "a" * 501})
    assert r.status_code == 422 and r.json()["error"]["code"] == "question_too_long"
    r = client.post("/api/workspaces/my/watches", json={"question": "a" * 501})
    assert r.status_code == 422 and r.json()["error"]["code"] == "question_too_long"
