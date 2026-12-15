"""One private writable workspace per browser session on the hosted copy (D-187).

The workspace id is a hash of the random session token (the token itself is only in the cookie),
the graph namespace is ``user_<id>``. The built-in workspace stays shared and read-only. Idle
workspaces are deleted after ``idle_seconds``; when the instance holds ``max_workspaces`` the
least recently used one is evicted to make room. Everything lives in the per-process app
database and graph file, so a restart clears it too.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable

from throughline.db.repo import Repo
from throughline.graph.store import validate_namespace
from throughline.workspaces import Workspace

PREFIX = "s"


def workspace_id_for(token: str) -> str:
    return PREFIX + hashlib.sha256(b"throughline-session:" + token.encode()).hexdigest()[:20]


class SessionWorkspaces:
    def __init__(
        self,
        repo: Repo,
        registry: dict[str, Workspace],
        *,
        max_workspaces: int = 200,
        idle_seconds: float = 24 * 3600,
        clock: Callable[[], float] = time.time,
        on_evict: Callable[[str], None] | None = None,
    ) -> None:
        self.repo = repo
        self.registry = registry
        self.max_workspaces = max(1, max_workspaces)
        self.idle_seconds = idle_seconds
        self._clock = clock
        self._on_evict = on_evict
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def count(self) -> int:
        return len(self._seen)

    def ensure(self, token: str) -> Workspace:
        wid = workspace_id_for(token)
        with self._lock:
            ws = self.registry.get(wid)
            if ws is None:
                while len(self._seen) >= self.max_workspaces:
                    self._evict_oldest()
                ws = Workspace(
                    id=wid,
                    name="My workspace",
                    kind="user",
                    read_only=False,
                    namespace=validate_namespace(f"user_{wid}"),
                )
                self.registry[wid] = ws
                self.repo.upsert_workspace(ws)
            self._seen[wid] = self._clock()
            return ws

    def _evict_oldest(self) -> None:
        oldest = min(self._seen, key=self._seen.__getitem__)
        self._drop(oldest)

    def _drop(self, wid: str) -> None:
        self._seen.pop(wid, None)
        self.registry.pop(wid, None)
        self.repo.delete_workspace(wid)
        if self._on_evict:
            self._on_evict(wid)

    def sweep(self) -> int:
        """Delete workspaces idle longer than ``idle_seconds``. Returns how many."""
        cutoff = self._clock() - self.idle_seconds
        with self._lock:
            stale = [w for w, seen in self._seen.items() if seen < cutoff]
            for wid in stale:
                self._drop(wid)
        return len(stale)
