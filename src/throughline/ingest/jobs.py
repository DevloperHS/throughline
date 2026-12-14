"""Background jobs for adding sources (SPEC 5 ``job`` table, issue #17).

One job per request. The job row holds the article ids in ``payload``; its state is ``queued``,
``running``, ``done`` or ``failed``. Work runs as an asyncio task in the server process, so a
restart loses a running job: ``SourcesService.recover`` then marks the half-done rows as failed
with the reason ``interrupted`` and the user retries them.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Coroutine
from typing import Any

from throughline.db.repo import JobRow, Repo

log = logging.getLogger("throughline.jobs")

JOB_QUEUED, JOB_RUNNING, JOB_DONE, JOB_FAILED = "queued", "running", "done", "failed"


class JobRunner:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo
        self._tasks: set[asyncio.Task[Any]] = set()

    def create(self, workspace_id: str, kind: str, article_ids: list[int], **extra: Any) -> int:
        payload = json.dumps({"article_ids": list(article_ids), **extra})
        return self.repo.insert_job(
            workspace_id,
            kind,
            state=JOB_QUEUED,
            payload=payload,
            article_id=article_ids[0] if len(article_ids) == 1 else None,
        )

    def spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def mark(self, job_id: int, state: str, error: str | None = None) -> None:
        values: dict[str, Any] = {"state": state}
        if error is not None:
            values["error"] = error
        self.repo.update_job(job_id, **values)

    @staticmethod
    def article_ids(job: JobRow) -> list[int]:
        try:
            return [int(i) for i in json.loads(job.payload or "{}").get("article_ids", [])]
        except (ValueError, TypeError, AttributeError):
            return []

    async def wait_all(self) -> None:
        """Wait for every running job (tests and shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
