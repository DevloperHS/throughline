"""Watch units: as-of parsing, day-end cutoff, explanation wording, v1 database migration."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime

import pytest

from throughline.answer.pipeline import as_of_cutoff
from throughline.db.repo import Repo
from throughline.watch.service import WatchError, WatchService, parse_as_of


def test_parse_as_of():
    assert parse_as_of(None) is None and parse_as_of("") is None
    assert parse_as_of("2023-11-22") == date(2023, 11, 22)
    for bad in ("2023-13-01", "2023-1-1", "tomorrow", "1800-01-01", "2023-11-22T10:00"):
        with pytest.raises(WatchError) as err:
            parse_as_of(bad)
        assert err.value.status == 422 and err.value.code == "invalid_as_of"
        assert bad not in err.value.message


def test_as_of_date_means_the_whole_day_a_timestamp_is_exact():
    end = as_of_cutoff("2023-11-22")
    assert end == datetime(2023, 11, 22, 23, 59, 59, 999999, tzinfo=UTC)
    assert as_of_cutoff(date(2023, 11, 22)) == end
    assert as_of_cutoff("2023-11-22T10:00:00+00:00") == datetime(2023, 11, 22, 10, tzinfo=UTC)
    assert as_of_cutoff(None) is None


def test_explanation_wording():
    cause = [
        {
            "title": "Altman is back",
            "outlet": "TechCrunch",
            "published_at": "2023-11-22T23:00:00+00:00",
        },
        {"title": "x", "outlet": None, "published_at": None},
    ]
    yes_no = lambda v: {"kind": "yes_no", "value": v}  # noqa: E731
    text = WatchService._explain(yes_no("no"), yes_no("yes"), cause)
    assert text == (
        "The answer changed from 'no' to 'yes' after \"Altman is back\" "
        "(TechCrunch, 2023-11-22) and 1 more was added."
    )
    gone = {"kind": "abstain", "value": "abstain"}
    assert "from no answer to 'yes'" in WatchService._explain(gone, yes_no("yes"), cause)
    assert "no newly added source" in WatchService._explain(yes_no("no"), yes_no("yes"), [])


def test_version_one_database_is_migrated_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
        INSERT INTO schema_version VALUES (1, 'x');
        CREATE TABLE workspace (id TEXT PRIMARY KEY, name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('builtin', 'user')),
            read_only INTEGER NOT NULL DEFAULT 0, namespace TEXT NOT NULL UNIQUE,
            min_published TEXT, max_published TEXT);
        CREATE TABLE watch (id INTEGER PRIMARY KEY AUTOINCREMENT, workspace_id TEXT NOT NULL,
            question TEXT NOT NULL, created_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE watch_check (id INTEGER PRIMARY KEY AUTOINCREMENT, watch_id INTEGER NOT NULL,
            checked_at TEXT NOT NULL, known_at TEXT, verdict TEXT, verdict_kind TEXT,
            answer_text TEXT, evidence_ids TEXT NOT NULL DEFAULT '[]',
            changed INTEGER NOT NULL DEFAULT 0, new_source_ids TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'checked'
                CHECK (status IN ('checked', 'not_checked_quota')));
        INSERT INTO workspace VALUES ('my', 'My', 'user', 0, 'user_my', NULL, NULL);
        INSERT INTO watch (workspace_id, question, created_at) VALUES ('my', 'Q?', 't');
        INSERT INTO watch_check (watch_id, checked_at, verdict, answer_text)
            VALUES (1, 't1', 'no', 'No.');
        """
    )
    conn.commit()
    conn.close()
    repo = Repo(path)
    repo.init()
    repo.init()  # idempotent
    assert repo.db.schema_version() == 2
    watch = repo.get_watch(1)
    assert watch is not None and watch.question == "Q?" and watch.as_of is None
    old = repo.list_watch_checks(1)[0]
    assert old.verdict == "no" and old.answer_text == "No." and old.answer_json is None
    new = repo.insert_watch_check(1, status="error", error="x", checked_at="t2")
    assert repo.get_watch_check(new).status == "error"


def test_version_two_database_is_rebuilt_to_allow_needs_review(tmp_path):
    path = tmp_path / "v2.db"
    repo = Repo(path)
    repo.init()
    repo.seed_workspaces()
    wid = repo.insert_watch("my", "Q?")
    repo.insert_watch_check(wid, checked_at="t1", verdict="no", status="checked")
    conn = sqlite3.connect(path)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'watch_check'").fetchone()[0]
    conn.execute("ALTER TABLE watch_check RENAME TO old_wc")
    conn.execute(sql.replace(", 'needs_review'", "").replace("watch_check", "watch_check", 1))
    conn.execute("INSERT INTO watch_check SELECT * FROM old_wc")
    conn.execute("DROP TABLE old_wc")
    conn.commit()
    conn.close()
    repo2 = Repo(path)
    repo2.init()
    new = repo2.insert_watch_check(wid, checked_at="t2", status="needs_review", error="x")
    assert repo2.get_watch_check(new).status == "needs_review"
    assert repo2.list_watch_checks(wid)[0].verdict == "no"
