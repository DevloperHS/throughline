"""Unit tests for the add-sources pieces that need no app: quota math, config, helpers."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from throughline.db.repo import ArticleRow, Repo
from throughline.ingest.analyse import ExtractedRelation
from throughline.ingest.pipeline import (
    DATE_WARNING,
    REASONS,
    extraction_from_json,
    extraction_to_json,
    parse_user_date,
    paste_url,
    redate,
    row_dict,
)
from throughline.ingest.quota import (
    IngestConfig,
    QuotaMeter,
    UserExtractClient,
    extraction_model,
    load_ingest_config,
)
from throughline.llm.bucket import RateLimiter
from throughline.llm.config import LLMConfig, ModelConfig, ProviderConfig

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


class FakeClient:
    def __init__(self, rpd=500, chain=("flash", "pin"), clock=lambda: NOW.timestamp()):
        models = {
            "flash": ModelConfig("flash", "g", rpm=15, tpm=250_000, rpd=rpd),
            "pin": ModelConfig("pin", "g", rpm=15, tpm=250_000, rpd=500),
        }
        self.config = LLMConfig(
            providers={"g": ProviderConfig("g", "K", "http://x.invalid")},
            models=models,
            roles={"extraction": list(chain), "answer": ["flash"]},
            pinned_model="pin",
        )
        self.limiter = RateLimiter(self.config, clock=clock)
        self.seen: list[dict] = []

    def complete(self, prompt, **kw):
        self.seen.append(kw)
        return "ok"


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "app.db")
    r.init()
    return r


def test_config_file_loads_and_has_the_agreed_defaults():
    cfg = load_ingest_config()
    assert cfg.daily_extraction_cap == 300 and cfg.pack_size == 3
    assert cfg.max_urls_per_request == 25 and cfg.fetch_concurrency == 4


def test_config_missing_file_gives_defaults(tmp_path):
    assert load_ingest_config(tmp_path / "none.toml") == IngestConfig()


def test_extraction_model_skips_the_eval_pinned_model():
    assert extraction_model(FakeClient()) == "flash"
    assert extraction_model(FakeClient(chain=("pin",))) is None


def test_user_extract_client_forces_one_model_without_fallback():
    c = FakeClient()
    UserExtractClient(c, "flash").complete("p", model="pin", role="extraction")
    assert c.seen == [{"model": "flash", "role": "extraction"}]


def test_meter_math_cap_provider_and_articles(repo):
    c = FakeClient(rpd=10)
    m = QuotaMeter(repo, c, cap=4, pack_size=3, clock=lambda: NOW.timestamp())
    st = m.status()
    assert st["calls_used"] == 0 and st["remaining_requests"] == 4
    assert st["articles_remaining"] == 12 and st["blocked_by"] is None
    m.record(3)
    assert m.used() == 3 and m.remaining_requests() == 1 and m.can_extract()
    assert m.status()["articles_remaining"] == 3
    m.record(1)
    assert not m.can_extract() and m.blocked_by() == "daily_cap"
    assert m.status()["articles_remaining"] == 0


def test_meter_provider_limit_binds_when_lower_than_cap(repo):
    c = FakeClient(rpd=2)
    for _ in range(2):
        c.limiter.acquire("flash", 10)
    m = QuotaMeter(repo, c, cap=300, clock=lambda: NOW.timestamp())
    assert m.remaining_requests() == 0 and m.blocked_by() == "provider_quota"
    assert m.status()["models"][0]["rpd"] == {"used": 2, "limit": 2, "remaining": 0}


def test_meter_day_is_the_pacific_day_and_resets_in_ist_terms(repo):
    # 2026-12-15 12:00 UTC is 04:00 Pacific: reset at 00:00 Pacific = 08:00 UTC = 13:30 IST.
    m = QuotaMeter(repo, FakeClient(), cap=5, clock=lambda: NOW.timestamp())
    st = m.status()
    assert st["day"] == "2026-12-15" and st["reset_in_seconds"] == 20 * 3600
    assert st["resets_at"] == "2026-12-16T08:00:00+00:00"
    assert st["resets_at_ist"] == "2026-12-16T13:30:00+05:30"


def test_usage_accessor_does_not_change_the_limiter():
    c = FakeClient()
    c.limiter.acquire("flash", 500)
    before = c.limiter.usage("flash")
    again = c.limiter.usage("flash")
    assert before == again == {"rpm_used": 1, "tpm_used": 500, "rpd_used": 1}


def test_parse_user_date_rules():
    assert parse_user_date("2023-09-01", NOW) == datetime(2023, 9, 1, tzinfo=UTC)
    for bad in ("", "soon", "1900-01-01", "2999-01-01", None):
        assert parse_user_date(bad, NOW) is None


def test_redate_moves_only_relations_that_took_the_article_date():
    rels = [
        ExtractedRelation("A", "Person", "CEO_OF", "B", "Organization", "2023-10-07", "q", True),
        ExtractedRelation(
            "A", "Person", "FOUNDED", "B", "Organization", "2020-01-01", "q", True, "", "", True
        ),
    ]
    from throughline.ingest.analyse import ArticleExtraction

    ex = ArticleExtraction(url="u", relations=rels)
    again = extraction_from_json("u", "t", extraction_to_json(ex))
    redate(again, "2023-09-01")
    assert [r.event_date for r in again.relations] == ["2023-09-01", "2020-01-01"]


def test_every_failure_reason_has_words_and_a_row_shape(repo):
    for reason, (words, _hint) in REASONS.items():
        assert words, reason
    row = ArticleRow(
        id=1, workspace_id="my", source_url="u", status="failed", fail_reason="paywalled_x"
    )
    out = row_dict(row)
    assert out["fail_message"] is None and out["cost_usd"] == 0.0
    out = row_dict(
        ArticleRow(
            id=2,
            workspace_id="my",
            source_url="u",
            status="ready",
            date_source="unknown_today",
            calls=0.333,
        )
    )
    assert out["date_warning"] == DATE_WARNING and out["can_retry"] is False
    assert {
        "article_id",
        "calls",
        "tokens_in",
        "tokens_out",
        "seconds",
        "stock_calls_estimate",
    } <= set(out)


def test_paste_url_is_stable_and_marked():
    assert paste_url("t", "x") == paste_url("t", "x") != paste_url("t", "y")
    assert paste_url("t", "x").startswith("pasted:")
