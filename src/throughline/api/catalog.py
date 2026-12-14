"""Source catalog for user workspaces, backed by the ``article`` table."""

from __future__ import annotations

from datetime import UTC, datetime

from throughline.answer.catalog import ArticleMeta
from throughline.db.repo import Repo


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class DbCatalog:
    """Maps an article URL (the SelfGraph source id) to its row in a user workspace."""

    def __init__(self, repo: Repo, workspace_id: str) -> None:
        self.repo = repo
        self.workspace_id = workspace_id

    def lookup(self, url: str) -> ArticleMeta | None:
        row = self.repo.get_article_by_url(self.workspace_id, url)
        if row is None:
            return None
        return ArticleMeta(row.source_url, row.title, row.outlet, _parse(row.published_at))
