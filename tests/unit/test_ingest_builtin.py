"""Built-in ingest job: planning, progress file and dry-run maths (no network, no graph)."""

from __future__ import annotations

import json

from test_extract_support import make_article

from throughline.ingest import builtin
from throughline.ingest.builtin import (
    ProgressFile,
    article_record,
    dry_run_report,
    make_packs,
    plan,
)


def arts(n):
    return [make_article(i) for i in range(n)]


def test_packs_follow_corpus_order() -> None:
    packs = make_packs(arts(7), 3)
    assert [[a.url[-1] for a in p] for p in packs] == [["0", "1", "2"], ["3", "4", "5"], ["6"]]


def test_plan_skips_done_urls_and_whole_done_packs() -> None:
    a = arts(7)
    done = {x.url: {"extraction": "ok"} for x in a[:3]} | {a[3].url: {"extraction": "ok"}}
    packs, todo = plan(a, done, pack=3, resume=True, retry_failed=False)
    assert [len(p) for p in packs] == [3, 1]  # pack 1 is skipped, pack 2 is still whole
    assert todo == {x.url for x in a[4:]}
    packs, todo = plan(a, done, pack=3, resume=False, retry_failed=False)
    assert len(packs) == 3 and len(todo) == 7


def test_retry_failed_reopens_only_failed_articles() -> None:
    a = arts(3)
    done = {x.url: {"extraction": "ok"} for x in a} | {a[1].url: {"extraction": "failed"}}
    assert plan(a, done, pack=3, resume=True, retry_failed=False)[0] == []
    packs, todo = plan(a, done, pack=3, resume=True, retry_failed=True)
    assert len(packs) == 1 and todo == {a[1].url}


def test_progress_round_trip(tmp_path) -> None:
    p = ProgressFile(tmp_path / "d.json", "ns", "sqlite", "extract.v2 sha256:x")
    p.load()
    assert p.records == {} and p.note == ""
    p.records["u"] = article_record(None, "created")
    p.totals.calls_uncached = 4
    p.save()
    q = ProgressFile(tmp_path / "d.json", "ns", "sqlite", "extract.v2 sha256:x")
    q.load()
    assert q.done("u") and q.totals.calls_uncached == 4 and q.base.calls_uncached == 4


def test_corrupt_progress_file_starts_over(tmp_path) -> None:
    path = tmp_path / "d.json"
    for garbage in ("{not json", "[]", '{"version": 1}', '{"version": 9}', ""):
        path.write_text(garbage, encoding="utf-8")
        p = ProgressFile(path, "ns", "sqlite", "pid")
        p.load()
        assert p.records == {} and p.totals.calls_uncached == 0
        if garbage:
            assert p.note
        path.unlink(missing_ok=True)
        path.with_name(path.name + ".corrupt").unlink(missing_ok=True)


def test_progress_for_another_namespace_backend_or_prompt_is_ignored(tmp_path) -> None:
    path = tmp_path / "d.json"
    p = ProgressFile(path, "ns", "sqlite", "pid")
    p.records["u"] = article_record(None, "created")
    p.save()
    for ns, backend, prompt in (("other", "sqlite", "pid"), ("ns", "hydradb", "pid"),
                                ("ns", "sqlite", "new")):  # fmt: skip
        q = ProgressFile(path, ns, backend, prompt)
        q.load()
        assert q.records == {} and "starting over" in q.note


def test_progress_file_missing_is_a_clean_start(tmp_path) -> None:
    p = ProgressFile(tmp_path / "none.json", "ns", "sqlite", "pid")
    p.load()
    assert p.records == {} and p.note == ""


class _Limiter:
    def used_today(self, model):
        return 18

    def seconds_until_reset(self, model):
        return 3600.0


class _Cfg:
    def chain(self, role):
        return ["flash"]

    def model(self, name):
        return type("M", (), {"rpm": 15, "tpm": 250_000, "rpd": 500})()


class _Client:
    config = _Cfg()
    limiter = _Limiter()


def test_dry_run_maths() -> None:
    a = [make_article(i, body="x" * 4000) for i in range(10)]
    packs = make_packs(a, 3)
    rep = dry_run_report(a, packs, _Client(), pack=3, concurrency=2, skipped=0)
    assert rep["planned_calls"] == 4 == rep["planned_calls_if_nothing_done"]
    assert rep["extraction_used_today"] == 18 and rep["extraction_headroom"] == 482
    assert rep["enough_headroom"] is True
    template = -(-len(builtin.load_template()) // 4)
    expected_in = 4 * template + 10 * (1000 + 250)
    assert rep["estimated_tokens_in"] == expected_in
    assert rep["estimated_tokens_out"] == 10 * 270
    assert rep["estimated_minutes"] == round(max(4 / 15, 4 * 5 / 2 / 60), 1)


def test_dry_run_flags_too_little_headroom() -> None:
    class Low(_Limiter):
        def used_today(self, model):
            return 499

    class C(_Client):
        limiter = Low()

    a = arts(9)
    rep = dry_run_report(a, make_packs(a, 3), C(), pack=3, concurrency=2, skipped=0)
    assert rep["extraction_headroom"] == 1 and rep["enough_headroom"] is False


def test_dry_run_counts_only_pending_packs() -> None:
    a = arts(9)
    done = {x.url: {"extraction": "ok"} for x in a[:6]}
    packs, todo = plan(a, done, pack=3, resume=True, retry_failed=False)
    rep = dry_run_report(a, packs, _Client(), pack=3, concurrency=2, skipped=len(a) - len(todo))
    assert rep["planned_calls"] == 1 and rep["articles_already_done"] == 6
    assert rep["planned_calls_if_nothing_done"] == 3
    json.dumps(rep)
