"""Built-in ingest job end to end on SQLiteStore with the fake provider (no network)."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

pytest.importorskip("selfgraph")

from throughline.graph import open_graph  # noqa: E402
from throughline.graph.store import GraphConfig  # noqa: E402
from throughline.ingest import builtin  # noqa: E402
from throughline.ingest.builtin import (  # noqa: E402
    ProgressFile,
    build_summary,
    run_ingest,
    save_summary,
)
from throughline.ingest.candidates import Candidate  # noqa: E402
from throughline.ingest.corpus import Article  # noqa: E402
from throughline.llm.bucket import RateLimiter  # noqa: E402
from throughline.llm.cache import DiskCache  # noqa: E402
from throughline.llm.client import ClientSettings, LLMClient  # noqa: E402
from throughline.llm.config import LLMConfig, ModelConfig, ProviderConfig  # noqa: E402
from throughline.llm.ledger import MemoryLedger  # noqa: E402
from throughline.llm.providers.fake import FakeProvider, rate_limited  # noqa: E402
from throughline.workspaces import Workspace  # noqa: E402

BUILTIN = Workspace(
    id="builtin_multihop",
    name="b",
    kind="builtin",
    read_only=True,
    namespace="builtin_multihop",
)
USER = Workspace(id="my", name="m", kind="user", read_only=False, namespace="user_my")
PUBLISHED = datetime(2023, 10, 7, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_client(
    tmp_path: Path, provider: FakeProvider, *, chain=("m2",), rpd: int = 10**6
) -> tuple[LLMClient, MemoryLedger]:
    models = {
        name: ModelConfig(name, "gemini", rpm=10_000, tpm=10**9, rpd=rpd) for name in ("m1", "m2")
    }
    config = LLMConfig(
        providers={"gemini": ProviderConfig("gemini", "KEY_ENV", "http://example.invalid")},
        models={**models, "pin": ModelConfig("pin", "gemini", rpm=5, tpm=1000, rpd=100)},
        roles={"answer": ["m2"], "extraction": list(chain)},
        pinned_model="pin",
    )
    clock = Clock()
    ledger = MemoryLedger()
    client = LLMClient(
        config,
        cache=DiskCache(tmp_path / "cache" / "eval", tmp_path / ".cache" / "llm"),
        limiter=RateLimiter(config, clock=clock, sleeper=clock.sleep),
        ledger=ledger,
        providers={"gemini": provider},
        settings=ClientSettings(max_attempts=2),
        clock=clock,
        sleeper=clock.sleep,
        jitter=lambda: 0.0,
    )
    return client, ledger


def make_articles(n: int) -> list[Article]:
    return [
        Article(
            url=f"https://news.test/{i:03d}",
            title=f"Story {i:03d}",
            body=(
                f"Acme Corp acquired Beta Inc on 2023-09-0{i % 9 + 1}. "
                f"Ann Lee is the CEO of Acme Corp. Story number {i:03d}."
            ),
            outlet="The Wire",
            published_at=PUBLISHED,
        )
        for i in range(n)
    ]


def item(index: int) -> dict:
    return {
        "article_index": index,
        "entities": [
            {"name": "Acme Corp", "type": "Organization"},
            {"name": "Beta Inc", "type": "Organization"},
            {"name": "Ann Lee", "type": "Person"},
        ],
        "relations": [
            {
                "from": "Acme Corp",
                "type": "ACQUIRED",
                "to": "Beta Inc",
                "date": "2023-09-01",
                "quote": "Acme Corp acquired Beta Inc",
            },
            {
                "from": "Ann Lee",
                "type": "CEO_OF",
                "to": "Acme Corp",
                "date": "",
                "quote": "Ann Lee is the CEO of Acme Corp.",
            },
        ],
    }


def good(call) -> str:
    n = call.prompt.count("=== ARTICLE ")
    return json.dumps({"articles": [item(i + 1) for i in range(n)]})


def fake_candidates(text: str) -> list[Candidate]:
    return [Candidate("Acme Corp", "Organization"), Candidate("Beta Inc", "Organization")]


@pytest.fixture
def cfg(tmp_path):
    return GraphConfig(sqlite_path=str(tmp_path / "graph.sqlite"))


def ingest(
    tmp_path, cfg, provider, articles, *, workspace=BUILTIN, namespace=None, client_kw=None, **kw
):
    """Run the job once on a fresh client (a new process) and return report, progress, ledger."""
    client, ledger = make_client(tmp_path, provider, **(client_kw or {}))
    progress = ProgressFile(
        tmp_path / "done.json", workspace.namespace, "sqlite", builtin.prompt_id()
    )
    progress.load()
    kw.setdefault("candidates", fake_candidates)

    async def go():
        async with open_graph(namespace or workspace.namespace, config=cfg) as g:
            return await run_ingest(
                articles, workspace, g, client=client, progress=progress, out=lambda s: None, **kw
            )

    return asyncio.run(go()), progress, ledger


def test_packs_in_corpus_order_and_one_call_per_pack(tmp_path, cfg) -> None:
    provider = FakeProvider(responder=good)
    arts = make_articles(7)
    report, progress, _ = ingest(tmp_path, cfg, provider, arts, concurrency=1)
    assert len(provider.calls) == 3  # 3 + 3 + 1
    titles = [re.findall(r"Title: (Story \d+)", c.prompt) for c in provider.calls]
    assert titles == [
        ["Story 000", "Story 001", "Story 002"],
        ["Story 003", "Story 004", "Story 005"],
        ["Story 006"],
    ]
    assert report.complete and report.processed == 7 and report.written == 7
    assert list(progress.records) == [a.url for a in arts]
    assert all(r["status"] == "created" for r in progress.records.values())


def test_concurrent_packs_keep_their_articles_together(tmp_path, cfg) -> None:
    provider = FakeProvider(responder=good)
    report, progress, _ = ingest(tmp_path, cfg, provider, make_articles(9), concurrency=3)
    assert report.complete and len(progress.records) == 9
    seen = sorted(tuple(re.findall(r"Title: (Story \d+)", c.prompt)) for c in provider.calls)
    assert seen == [
        ("Story 000", "Story 001", "Story 002"),
        ("Story 003", "Story 004", "Story 005"),
        ("Story 006", "Story 007", "Story 008"),
    ]


def test_resume_skips_done_urls_with_zero_calls(tmp_path, cfg) -> None:
    arts = make_articles(6)
    provider = FakeProvider(responder=good)
    ingest(tmp_path, cfg, provider, arts[:3], concurrency=1)  # first pack only
    assert len(provider.calls) == 1
    provider2 = FakeProvider(responder=good)
    report, progress, ledger = ingest(tmp_path, cfg, provider2, arts, concurrency=1)
    assert report.skipped_done == 3 and report.processed == 3
    assert len(provider2.calls) == 1  # only the second pack
    assert len(progress.records) == 6

    provider3 = FakeProvider(responder=good)
    report3, _, ledger3 = ingest(tmp_path, cfg, provider3, arts, concurrency=1)
    assert report3.skipped_done == 6 and report3.processed == 0 and report3.packs_done == 0
    assert provider3.calls == [] and ledger3.entries() == []  # nothing called, not even the cache


def test_second_run_without_resume_replays_the_cache_and_writes_nothing(tmp_path, cfg) -> None:
    arts = make_articles(7)
    provider = FakeProvider(responder=good)
    first, progress, _ = ingest(tmp_path, cfg, provider, arts)
    assert first.written == 7
    provider2 = FakeProvider(responder=good)
    again, progress2, ledger = ingest(tmp_path, cfg, provider2, arts, resume=False)
    assert provider2.calls == []  # cache replay: zero provider calls
    assert again.ledger["calls_uncached"] == 0 and again.ledger["calls_cached"] == 3
    assert again.written == 0 and again.unchanged == 7  # zero net writes
    assert all(r["status"] == "created" for r in progress2.records.values())  # first status kept


def test_failed_extraction_is_still_written_as_passages(tmp_path, cfg) -> None:
    provider = FakeProvider(responder=lambda call: "this is not json")
    arts = make_articles(1)
    report, progress, _ = ingest(tmp_path, cfg, provider, arts, min_sample=100)
    rec = progress.records[arts[0].url]
    assert rec["extraction"] == "failed" and rec["status"] == "created" and rec["relations"] == 0
    assert report.failed_extraction == 1 and report.write_errors == []

    async def passages():
        async with open_graph(BUILTIN.namespace, config=cfg) as g:
            res = await g.retrieve("Acme Corp", numbered=True)
            return [e.source_id for e in res.evidence if e.kind == "passage"]

    assert asyncio.run(passages()) == [arts[0].url]


def test_stops_when_more_than_five_percent_fail(tmp_path, cfg) -> None:
    provider = FakeProvider(responder=lambda call: "this is not json")
    report, progress, _ = ingest(
        tmp_path, cfg, provider, make_articles(30), concurrency=1, min_sample=6
    )
    assert report.stopped and "failed" in report.stopped
    assert report.packs_done == 2 and report.packs_planned == 10  # stopped after 6 articles
    assert len(progress.records) == 6  # the written ones are saved; the rest are untouched
    # a stop leaves the file in a state a later run can resume from
    reloaded = ProgressFile(
        tmp_path / "done.json", "builtin_multihop", "sqlite", builtin.prompt_id()
    )
    reloaded.load()
    assert len(reloaded.records) == 6


def test_stops_on_a_429_storm(tmp_path, cfg) -> None:
    provider = FakeProvider(responder=lambda call: rate_limited("0"))
    report, _, ledger = ingest(
        tmp_path,
        cfg,
        provider,
        make_articles(60),
        concurrency=1,
        storm_window=6,
        min_sample=1000,
        cooldown_seconds=0,
    )
    assert report.stopped and "429/503" in report.stopped
    assert report.packs_done < report.packs_planned
    assert report.ledger["n429"] >= 6


def test_mixed_throttling_below_the_ratio_does_not_stop(tmp_path, cfg) -> None:
    # every call: 503 on the first attempt, then ok (50% of attempts throttled, under 80%)
    state = {"n": 0}

    def responder(call):
        state["n"] += 1
        return rate_limited("0") if state["n"] % 2 else good(call)

    report, progress, _ = ingest(
        tmp_path, cfg, FakeProvider(responder=responder), make_articles(30),
        concurrency=1, storm_window=6, cooldown_seconds=0,
    )  # fmt: skip
    assert report.stopped is None and len(progress.records) == 30
    assert report.ledger["n429"] == 10


def test_stops_when_flash_lite_headroom_would_drop_under_the_minimum(tmp_path, cfg) -> None:
    report, progress, _ = ingest(
        tmp_path, cfg, FakeProvider(responder=good), make_articles(30), concurrency=1,
        client_kw={"rpd": 45}, min_headroom=40,
    )  # fmt: skip
    assert report.stopped and "Flash-Lite requests left" in report.stopped
    assert report.packs_done < report.packs_planned  # 45 - 6 calls = 39 left, under 40
    assert 0 < len(progress.records) < 30


def test_fallback_model_packs_are_recorded_and_replay_from_the_cache(tmp_path, cfg) -> None:
    def responder(call):
        return rate_limited("0") if call.model == "m1" else good(call)

    arts = make_articles(6)
    chain = {"chain": ("m1", "m2")}
    provider = FakeProvider(responder=responder)
    report, progress, _ = ingest(
        tmp_path, cfg, provider, arts, concurrency=1, client_kw=chain, cooldown_seconds=0
    )
    assert report.complete
    assert {r["model"] for r in progress.records.values()} == {"m2"}
    s = build_summary(progress, report, namespace="builtin_multihop", backend="sqlite")
    assert s["articles_by_model"] == {"m2": 6} and s["llm"]["calls_by_model"] == {"m2": 2}
    # a second run on a fresh client replays both packs from the cache across the chain
    provider2 = FakeProvider(responder=responder)
    again, _, _ = ingest(
        tmp_path, cfg, provider2, arts, concurrency=1, resume=False, client_kw=chain
    )
    assert provider2.calls == [] and again.ledger["calls_cached"] == 2
    assert again.ledger["calls_uncached"] == 0


def test_builtin_flag_only_for_the_builtin_workspace(tmp_path, cfg) -> None:
    provider = FakeProvider(responder=good)
    with pytest.raises(ValueError, match="built-in workspace"):
        ingest(tmp_path, cfg, provider, make_articles(3), workspace=USER)
    assert not (tmp_path / "done.json").exists()


def test_namespace_mismatch_writes_nothing(tmp_path, cfg) -> None:
    from throughline.graph.writer import NamespaceMismatchError

    provider = FakeProvider(responder=good)
    with pytest.raises(NamespaceMismatchError):
        ingest(tmp_path, cfg, provider, make_articles(3), namespace="user_other")


def test_only_the_builtin_job_passes_builtin_ingest() -> None:
    src = Path(builtin.__file__).resolve().parents[1]
    hits = {
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if p.name != "writer.py" and "builtin_ingest=True" in p.read_text(encoding="utf-8")
    }  # the writer only defines the flag
    assert hits == {"ingest/builtin.py"}


def test_summary_schema_and_numbers(tmp_path, cfg) -> None:
    arts = make_articles(7)
    provider = FakeProvider(responder=good)
    report, progress, ledger = ingest(tmp_path, cfg, provider, arts)
    s = build_summary(progress, report, namespace="builtin_multihop", backend="sqlite")
    assert set(s) == {
        "version", "generated_at", "complete", "stopped", "namespace", "backend",
        "prompt_version", "prompt_id", "selfgraph_pin", "models",
        "articles_by_model", "articles", "llm",
        "stock_pipeline", "time", "relations", "this_run",
    }  # fmt: skip
    assert s["articles"] == {
        "total": 7, "recorded": 7, "written": 7, "unchanged": 0,
        "failed_extraction": 0, "empty_extraction": 0, "write_errors": 0,
    }  # fmt: skip
    assert s["llm"]["calls_uncached"] == 3 == len(provider.calls)
    assert s["llm"]["tokens_in"] == sum(e.tokens_in for e in ledger.entries())
    assert s["llm"]["retries_429"] == 0 and s["llm"]["retries_503"] == 0
    assert s["llm"]["latency_seconds_uncached"]["p95"] is not None
    assert s["relations"]["kept"] == 14
    assert s["relations"]["type_histogram"] == {"ACQUIRED": 7, "CEO_OF": 7}
    assert s["relations"]["per_article_mean"] == 2.0 and s["relations"]["per_article_max"] == 2
    assert s["relations"]["related_to_share"] == 0.0
    assert s["stock_pipeline"]["calls_estimate"] >= 7 * 4
    assert s["stock_pipeline"]["calls_avoided"] == s["stock_pipeline"]["calls_estimate"] - 3
    assert s["models"] == {"m2": 3} and s["complete"] is True
    assert s["prompt_id"].startswith(s["prompt_version"])
    # stable fields do not change on rebuild, only generated_at may
    again = build_summary(progress, report, namespace="builtin_multihop", backend="sqlite")
    again["generated_at"] = s["generated_at"]
    assert again == s
    json.dumps(s)


def test_replay_summary_never_overwrites_a_summary_with_calls(tmp_path, cfg, monkeypatch) -> None:
    monkeypatch.setattr(builtin, "REPLAY_PATH", tmp_path / "replay.json")
    arts = make_articles(4)
    report, progress, _ = ingest(tmp_path, cfg, FakeProvider(responder=good), arts)
    dest = tmp_path / "summary.json"
    first = build_summary(progress, report, namespace="builtin_multihop", backend="sqlite")
    assert save_summary(first, dest, explicit=False) == dest
    report2, progress2, _ = ingest(tmp_path, cfg, FakeProvider(responder=good), arts)  # all done
    replay = build_summary(progress2, report2, namespace="builtin_multihop", backend="sqlite")
    assert replay["this_run"]["calls_uncached"] == 0
    assert save_summary(replay, dest, explicit=False) == tmp_path / "replay.json"
    assert json.loads(dest.read_text())["generated_at"] == first["generated_at"]


# --- CLI -------------------------------------------------------------------------------------
def write_corpus(path: Path, n: int) -> Path:
    path.write_text(
        json.dumps(
            [
                {
                    "title": a.title,
                    "author": "Pat",
                    "source": "The Wire",
                    "published_at": "2023-10-07 12:00:00",
                    "category": "business",
                    "url": a.url,
                    "body": a.body,
                }
                for a in make_articles(n)
            ]
        ),
        encoding="utf-8",
    )
    return path


def cli(tmp_path, monkeypatch, provider, *extra, n=10):
    monkeypatch.setenv("THROUGHLINE_GRAPH_SQLITE_PATH", str(tmp_path / "cli.sqlite"))
    client, ledger = make_client(tmp_path, provider)
    argv = [
        "--backend", "sqlite",
        "--corpus", str(write_corpus(tmp_path / "corpus.json", n)),
        "--progress-file", str(tmp_path / "cli_done.json"),
        "--summary", str(tmp_path / "cli_summary.json"),
        *extra,
    ]  # fmt: skip
    return builtin.main(argv, client=client, candidates=fake_candidates), ledger


def test_cli_limit_and_summary(tmp_path, monkeypatch, capsys) -> None:
    provider = FakeProvider(responder=good)
    code, _ = cli(tmp_path, monkeypatch, provider, "--limit", "4")
    assert code == 0 and len(provider.calls) == 2  # 3 + 1
    summary = json.loads((tmp_path / "cli_summary.json").read_text(encoding="utf-8"))
    assert summary["articles"]["total"] == 4 and summary["articles"]["written"] == 4
    done = json.loads((tmp_path / "cli_done.json").read_text(encoding="utf-8"))
    assert list(done["records"]) == [f"https://news.test/{i:03d}" for i in range(4)]
    assert "[pack 2/2]" in capsys.readouterr().out


def test_cli_dry_run_calls_nothing_and_writes_nothing(tmp_path, monkeypatch, capsys) -> None:
    provider = FakeProvider(responder=good)
    code, ledger = cli(tmp_path, monkeypatch, provider, "--dry-run", n=10)
    out = capsys.readouterr().out
    assert code == 0 and provider.calls == [] and ledger.entries() == []
    assert not (tmp_path / "cli_done.json").exists() and not (tmp_path / "cli.sqlite").exists()
    rep = json.loads(out[: out.index("\n}") + 2])
    assert rep["planned_calls"] == 4 == -(-10 // 3)  # ceil(10 / 3)
    assert rep["extraction_headroom"] == 10**6 and rep["extraction_used_today"] == 0
    assert rep["estimated_tokens_in"] > 0 and rep["estimated_tokens_out"] == 10 * 270


def test_cli_missing_corpus_names_the_fetch_command(tmp_path, capsys) -> None:
    code = builtin.main(["--corpus", str(tmp_path / "nope.json")])
    assert code == 2 and "scripts/fetch_multihop.py" in capsys.readouterr().out
