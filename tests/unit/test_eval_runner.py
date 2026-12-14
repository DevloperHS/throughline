"""Runner: resumable CSV, error rows, lock, built-in only, CSV schema."""

from __future__ import annotations

import asyncio
import csv
import os

import pytest

from throughline.eval import runner
from throughline.eval.runner import (
    COLUMNS,
    RunLock,
    RunLocked,
    WorkspaceRefused,
    read_rows,
    require_builtin,
    run_eval,
)
from throughline.eval.types import SystemAnswer
from throughline.ingest.corpus import Evidence, Query
from throughline.workspaces import load_workspaces


def queries(n: int = 4) -> list[Query]:
    kinds = ["comparison_query", "inference_query", "temporal_query", "null_query"]
    golds = ["Yes", "OpenAI", "no", "Insufficient information."]
    return [
        Query(
            index=i,
            text=f"question {i}?",
            answer=golds[i % 4],
            question_type=kinds[i % 4],
            evidence=(Evidence(url=f"https://x.test/{i}", title="t"),) if i % 4 != 3 else (),
        )
        for i in range(n)
    ]


class FakeSystem:
    def __init__(self, name: str, fail_on: set[str] | None = None) -> None:
        self.name = name
        self.calls: list[str] = []
        self.fail_on = fail_on or set()

    async def answer(self, question: str) -> SystemAnswer:
        self.calls.append(question)
        if question in self.fail_on:
            raise RuntimeError("boom")
        n = int(question.split()[1].rstrip("?"))
        text = ["Yes [1].", "OpenAI [1].", "No [1].", ""][n % 4]
        return SystemAnswer(
            text=text,
            abstained=n % 4 == 3,
            state="abstain" if n % 4 == 3 else "answered",
            tokens_in=100,
            tokens_out=5,
            calls=1,
            seconds_wall=1.5,
            seconds_llm=1.0,
            evidence_urls=[f"https://x.test/{n}"],
            model="m",
            prompt_version="answer.v1",
        )


def run(qs, systems, out, **kw):
    return asyncio.run(run_eval(qs, systems, out, **kw))


def test_csv_schema_and_values(tmp_path):
    run(queries(), {"graph": FakeSystem("graph")}, tmp_path)
    assert COLUMNS == [
        "id", "type", "question", "gold", "system", "answer", "correct", "abstained", "state",
        "tokens_in", "tokens_out", "seconds_llm", "seconds_wall", "calls", "cache_hit", "model",
        "evidence_hit", "prompt_version", "error",
    ]  # fmt: skip
    rows = read_rows(tmp_path / "questions.csv")
    assert len(rows) == 4
    assert [r["correct"] for r in rows] == ["1", "1", "1", "1"]
    assert rows[0]["evidence_hit"] == "1/1" and rows[3]["evidence_hit"] == ""
    assert rows[3]["abstained"] == "1" and rows[3]["state"] == "abstain"
    with (tmp_path / "questions.csv").open(encoding="utf-8", newline="") as fh:
        assert next(csv.reader(fh)) == COLUMNS


def test_rerun_skips_done_rows_and_resumes_after_a_kill(tmp_path):
    qs = queries(4)
    first = FakeSystem("graph")
    stats = run(qs[:2], {"graph": first}, tmp_path)  # "killed" after two questions
    assert stats.done == 2 and len(first.calls) == 2
    second = FakeSystem("graph")
    stats = run(qs, {"graph": second}, tmp_path)
    assert stats.skipped == 2 and stats.done == 2
    assert sorted(second.calls) == ["question 2?", "question 3?"]
    assert len(read_rows(tmp_path / "questions.csv")) == 4
    third = FakeSystem("graph")
    assert run(qs, {"graph": third}, tmp_path).done == 0 and third.calls == []


def test_error_is_recorded_wrong_and_retried(tmp_path):
    qs = queries(2)
    run(qs, {"graph": FakeSystem("graph", fail_on={"question 1?"})}, tmp_path, concurrency=2)
    rows = read_rows(tmp_path / "questions.csv")
    bad = next(r for r in rows if r["id"] == qs[1].id)
    assert bad["state"] == "error" and bad["correct"] == "0" and "boom" in bad["error"]
    healed = FakeSystem("graph")
    stats = run(qs, {"graph": healed}, tmp_path)
    assert healed.calls == ["question 1?"] and stats.done == 1
    last = runner.last_rows(read_rows(tmp_path / "questions.csv"))
    assert last[(qs[1].id, "graph")]["state"] == "answered"


def test_two_systems_share_the_file(tmp_path):
    run(queries(2), {"graph": FakeSystem("graph"), "vector": FakeSystem("vector")}, tmp_path)
    rows = read_rows(tmp_path / "questions.csv")
    assert sorted((r["id"], r["system"]) for r in rows) == [
        ("q0000", "graph"),
        ("q0000", "vector"),
        ("q0001", "graph"),
        ("q0001", "vector"),
    ]


def test_refuses_non_builtin_workspace():
    workspaces = load_workspaces()
    assert require_builtin(workspaces["builtin_multihop"]).id == "builtin_multihop"
    with pytest.raises(WorkspaceRefused):
        require_builtin(workspaces["my"])
    with pytest.raises(WorkspaceRefused):
        run(queries(1), {"graph": FakeSystem("graph")}, "x", workspace=workspaces["my"])
    assert runner.main(["--workspace", "my", "--limit", "1"]) == 2


def test_lock_blocks_a_live_run_and_replaces_a_stale_one(tmp_path):
    path = tmp_path / "questions.csv"
    lock = path.with_name("questions.csv.lock")
    lock.write_text("99999999", encoding="utf-8")  # no such process
    with RunLock(path):
        assert lock.read_text(encoding="utf-8") == str(os.getpid())
    assert not lock.exists()
    parent = os.getppid()
    if parent > 0 and runner._pid_alive(parent):
        lock.write_text(str(parent), encoding="utf-8")
        with pytest.raises(RunLocked):
            RunLock(path).__enter__()
