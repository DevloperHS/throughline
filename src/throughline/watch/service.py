"""Watch service (SPEC 6.4): save a question, check it, refresh, and explain a flip.

Rules in short:

- A check is one ``ask`` with ``known_at = now``. The stored check keeps the full answer JSON, so
  the old answer is shown exactly as it was (never regenerated). ``reread`` re-reads an old
  state with ``known_at = that check's time`` as a verification path.
- *Changed* uses ``compare_verdicts`` only (D-008): wording never counts; abstain versus an
  answer does. Two answers of different kinds are not comparable: the check is stored with status
  ``needs_review`` and is never a change (D-170).
- A watch is re-asked only when the workspace has something newer than its last good check (an
  article written at or after it), or its last check did not finish. Otherwise: 0 calls.
- One watch failing never stops the others; a failed check is stored ``error`` and is never a
  "changed". No stack trace, key or path reaches a stored or returned message.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from throughline.answer import ask as run_ask
from throughline.answer.verdict import CHANGED, NOT_COMPARABLE, compare_verdicts
from throughline.db.repo import Repo, WatchCheckRow, WatchRow
from throughline.workspaces import Workspace

log = logging.getLogger("throughline.watch")

CALLS_PER_WATCH = 2  # one answer call plus the occasional citation retry (SPEC 6.2)
DEFAULT_MAX_WATCHES = 10
REVIEW_NOTE = "The answer is worded differently; compare the two answers yourself"
GOOD_STATUSES = ("checked", "needs_review")  # a check that finished with an answer
CHECK_FAILED = "The check could not finish. It will be tried again on the next refresh."
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MIN_AS_OF = date(1900, 1, 1)


class WatchError(Exception):
    """A request problem with a code the route turns into an API error."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def parse_as_of(value: str | None) -> date | None:
    """``YYYY-MM-DD`` to a date; blank or None is no as-of. Raises ``WatchError`` 422 otherwise."""
    if value is None or value == "":
        return None
    try:
        if not _DATE_RE.match(value):
            raise ValueError
        parsed = date.fromisoformat(value)
        if parsed < MIN_AS_OF:
            raise ValueError
    except ValueError:
        raise WatchError(422, "invalid_as_of", "as_of must be a date written YYYY-MM-DD.") from None
    return parsed


def _stamp(moment: datetime) -> str:
    """ISO time to the millisecond: ``known_at`` must not round down, or a write made in the
    same second as a check would be hidden when the old state is read again."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds")


def _verdict(kind: str | None, value: str | None) -> dict[str, str]:
    return {"kind": kind or "abstain", "value": value or "abstain"}


def _verdict_of(verdict: dict[str, Any]) -> dict[str, str]:
    return _verdict(verdict.get("kind"), verdict.get("value"))


def _shown(row: WatchCheckRow | None) -> str:
    if row is None or row.verdict in (None, "abstain"):
        return "no answer"
    return str(row.verdict)


class WatchService:
    """Everything the watch routes do. ``ctx`` is the app state (repo, pool, catalog, client)."""

    def __init__(
        self,
        ctx: Any,
        *,
        resume: Callable[[Workspace], Any] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.ctx = ctx
        self.repo: Repo = ctx.repo
        self._resume = resume
        self._clock = clock or (lambda: datetime.now(UTC))

    # --- helpers -------------------------------------------------------------------------
    @property
    def max_watches(self) -> int:
        return int(getattr(self.ctx.settings, "max_watches", DEFAULT_MAX_WATCHES))

    def _now(self) -> datetime:
        return self._clock().astimezone(UTC)

    def _watch(self, workspace_id: str, watch_id: int) -> WatchRow:
        w = self.repo.get_watch(watch_id)
        if w is None or w.workspace_id != workspace_id:
            raise WatchError(404, "watch_not_found", "Unknown watch.")
        return w

    def get_watch(self, watch_id: int) -> WatchRow:
        w = self.repo.get_watch(watch_id)
        if w is None:
            raise WatchError(404, "watch_not_found", "Unknown watch.")
        return w

    def _meta(self, ws: Workspace, url: str) -> dict[str, Any]:
        meta = None
        try:
            meta = self.ctx.catalog(ws).lookup(url)
        except Exception as exc:  # a catalog problem must not break a check
            log.warning("catalog lookup failed: %s", type(exc).__name__)
        return {
            "title": meta.title if meta else url,
            "outlet": meta.outlet if meta else None,
            "url": url,
            "published_at": meta.published_at.isoformat() if meta and meta.published_at else None,
        }

    # --- check -> JSON -------------------------------------------------------------------
    def check_dict(
        self, row: WatchCheckRow, *, watch: WatchRow | None = None, full: bool = False
    ) -> dict[str, Any]:
        out: dict[str, Any] = {
            "check_id": row.id,
            "watch_id": row.watch_id,
            "checked_at": row.checked_at,
            "known_at": row.known_at,
            "verdict": row.verdict,
            "verdict_kind": row.verdict_kind,
            "answer_text": row.answer_text,
            "evidence_ids": row.evidence_ids or [],
            "changed": row.changed,
            "new_source_ids": row.new_source_ids or [],
            "status": row.status,
            "previous_check_id": row.previous_id,
            "error": row.error,
        }
        if watch is not None:
            out["question"] = watch.question
            out["as_of"] = watch.as_of
        if row.diff_json:
            out["diff"] = row.diff_json
        if full and row.answer_json:
            out["answer"] = row.answer_json
        return out

    def watch_item(self, w: WatchRow) -> dict[str, Any]:
        checks = self.repo.list_watch_checks(w.id)
        latest = checks[-1] if checks else None
        if latest is None or latest.status not in GOOD_STATUSES:
            state = "not_checked_yet"
        elif latest.status == "needs_review":
            state = "needs_review"
        else:
            state = "changed" if latest.changed else "no_change"
        return {
            "watch_id": w.id,
            "question": w.question,
            "as_of": w.as_of,
            "created_at": w.created_at,
            "active": w.active,
            "checks": len(checks),
            "latest": self.check_dict(latest, watch=w) if latest else None,
            "state": state,
        }

    # --- create / list / delete -----------------------------------------------------------
    async def create(self, ws: Workspace, question: str, as_of: str | None) -> dict[str, Any]:
        question = (question or "").strip()
        if not question:
            raise WatchError(422, "empty_question", "Type a question first.")
        if len(question) > 500:
            raise WatchError(422, "question_too_long", "Questions can be up to 500 characters.")
        as_of_date = parse_as_of(as_of)
        as_of_text = as_of_date.isoformat() if as_of_date else None
        active = self.repo.list_watches(ws.id, active_only=True)
        for w in active:
            if w.question == question and (w.as_of or None) == as_of_text:
                checks = self.repo.list_watch_checks(w.id)
                latest = checks[-1] if checks else None
                return {
                    "watch_id": w.id,
                    "already_watching": True,
                    "check": self.check_dict(latest, watch=w) if latest else None,
                }
        if len(active) >= self.max_watches:
            raise WatchError(
                422,
                "too_many_watches",
                f"You can watch at most {self.max_watches} questions. Stop watching one first.",
            )
        watch_id = self.repo.insert_watch(ws.id, question, as_of_text)
        w = self.repo.get_watch(watch_id)
        assert w is not None
        check = await self._check(ws, w, previous=None)
        return {"watch_id": watch_id, "check": self.check_dict(check, watch=w)}

    def list_items(self, ws: Workspace) -> dict[str, Any]:
        return {"items": [self.watch_item(w) for w in self.repo.list_watches(ws.id)]}

    def deactivate(self, ws: Workspace, watch_id: int) -> None:
        w = self._watch(ws.id, watch_id)
        self.repo.update_watch(w.id, active=False)

    def history(self, watch_id: int) -> dict[str, Any]:
        w = self.get_watch(watch_id)
        rows = self.repo.list_watch_checks(w.id)
        by_id = {r.id: r for r in rows}
        checks = []
        for r in rows:
            item = self.check_dict(r, watch=w, full=True)
            prev = by_id.get(r.previous_id) if r.previous_id else None
            if r.changed and prev is not None:
                item["previous"] = self.check_dict(prev, watch=w, full=True)
                item["superseded_note"] = (
                    f"This answer ({_shown(r)}) replaced the earlier one ({_shown(prev)}) "
                    "after new sources were added."
                )
            checks.append(item)
        return {"watch_id": w.id, "question": w.question, "active": w.active, "checks": checks}

    # --- one check ---------------------------------------------------------------------
    def _last(self, watch_id: int, *, good_only: bool = False) -> WatchCheckRow | None:
        for row in reversed(self.repo.list_watch_checks(watch_id)):
            if not good_only or row.status in GOOD_STATUSES:
                return row
        return None

    async def _ask(
        self, ws: Workspace, w: WatchRow, *, known_at: datetime
    ) -> Any:  # the Answer, or None on failure
        c = self.ctx
        try:
            as_of = parse_as_of(w.as_of)
            async with c.asks:
                graph = await c.pool.get(ws)
                answer = await run_ask(
                    ws,
                    w.question,
                    graph=graph,
                    catalog=c.catalog(ws),
                    client=c.client(),
                    as_of=as_of,
                    known_at=known_at,
                    config=c.settings.answer_config,
                    answerable_gate=c.settings.answerable_gate,
                )
        except Exception as exc:
            log.error("watch ask failed: %s", type(exc).__name__)
            return None
        if answer.state == "error":
            log.warning("watch ask ended in error state: %s", (answer.error or "").split(":")[0])
            return None
        return answer

    async def _check(
        self, ws: Workspace, w: WatchRow, previous: WatchCheckRow | None
    ) -> WatchCheckRow:
        """Ask once, store the check (with the diff on a change) and return it."""
        now = self._now()
        stamp = _stamp(now)
        marker = self.repo.article_marker(ws.id)  # read first: a later write is seen next time
        answer = await self._ask(ws, w, known_at=now)
        if answer is None:
            return self._store_failure(w, stamp, previous, "error", CHECK_FAILED)
        payload = answer.to_dict()
        urls = sorted(
            {
                *(payload.get("evidence_urls") or []),
                *(s["url"] for s in payload.get("sources") or [] if s.get("url")),
            }
        )
        verdict = payload.get("verdict") or {}
        old = previous if previous is not None and previous.status in GOOD_STATUSES else None
        outcome = (
            compare_verdicts(_verdict(old.verdict_kind, old.verdict), _verdict_of(verdict))
            if old is not None
            else None
        )
        changed = outcome == CHANGED
        review = outcome == NOT_COMPARABLE
        old_urls = set(old.evidence_ids or []) if old is not None else set()
        new_ids = [u for u in urls if u not in old_urls] if changed else []
        diff = self._diff(ws, old, payload, new_ids, stamp) if changed and old else None
        check_id = self.repo.insert_watch_check(
            w.id,
            checked_at=stamp,
            known_at=stamp,
            verdict=verdict.get("value"),
            verdict_kind=verdict.get("kind"),
            answer_text=payload.get("answer"),
            evidence_ids=urls,
            changed=changed,
            new_source_ids=new_ids,
            status="needs_review" if review else "checked",
            error=REVIEW_NOTE if review else None,
            answer_json=payload,
            diff_json=diff,
            previous_id=old.id if old is not None else None,
            marker=marker,
        )
        row = self.repo.get_watch_check(check_id)
        assert row is not None
        return row

    def _store_failure(
        self,
        w: WatchRow,
        stamp: str,
        previous: WatchCheckRow | None,
        status: str,
        message: str,
    ) -> WatchCheckRow:
        check_id = self.repo.insert_watch_check(
            w.id,
            checked_at=stamp,
            known_at=stamp,
            status=status,
            error=message,
            previous_id=previous.id if previous else None,
        )
        row = self.repo.get_watch_check(check_id)
        assert row is not None
        return row

    # --- the old-versus-new payload (issue #22) -------------------------------------------
    def _diff(
        self,
        ws: Workspace,
        old: WatchCheckRow,
        new_payload: dict[str, Any],
        new_ids: list[str],
        stamp: str,
    ) -> dict[str, Any]:
        old_payload = old.answer_json or {}
        caused_by: list[dict[str, Any]] = []
        numbers = {
            s.get("url"): s.get("n") for s in new_payload.get("sources") or [] if s.get("url")
        }
        for url in new_ids:
            caused_by.append({"n": numbers.get(url), **self._meta(ws, url)})
        caused_by.sort(key=lambda c: (c["published_at"] or "", c["url"]))

        def side(row_payload: dict[str, Any], checked_at: str, verdict: dict) -> dict[str, Any]:
            return {
                "answer": row_payload.get("answer"),
                "verdict": verdict.get("value"),
                "verdict_kind": verdict.get("kind"),
                "state": row_payload.get("state"),
                "as_of": row_payload.get("as_of"),
                "checked_at": checked_at,
                "sources": [
                    {k: s.get(k) for k in ("n", "title", "outlet", "url", "published_at")}
                    for s in row_payload.get("sources") or []
                ],
            }

        old_v = _verdict(old.verdict_kind, old.verdict)
        new_v = new_payload.get("verdict") or {}
        return {
            "old": side(old_payload, old.checked_at, old_v),
            "new": side(new_payload, stamp, new_v),
            "caused_by": caused_by,
            "explanation": self._explain(old_v, new_v, caused_by),
        }

    @staticmethod
    def _explain(old_v: dict, new_v: dict, caused_by: list[dict[str, Any]]) -> str:
        def word(v: dict) -> str:
            return "no answer" if v.get("kind") == "abstain" else f"'{v.get('value')}'"

        head = f"The answer changed from {word(old_v)} to {word(new_v)}"
        if not caused_by:
            return head + "; no newly added source could be identified."
        first = caused_by[0]
        outlet = f"{first['outlet']}, " if first.get("outlet") else ""
        when = f"{first['published_at'][:10]}" if first.get("published_at") else "undated"
        more = f" and {len(caused_by) - 1} more" if len(caused_by) > 1 else ""
        return f'{head} after "{first["title"]}" ({outlet}{when}){more} was added.'

    # --- re-reading an old state (verification path) -----------------------------------
    async def reread(self, ws: Workspace, check_id: int) -> dict[str, Any] | None:
        """Ask the same question as it was known at a stored check's time. Costs a real ask; the
        stored check is never touched. Returns the Answer JSON, or None on failure."""
        row = self.repo.get_watch_check(check_id)
        if row is None:
            raise WatchError(404, "check_not_found", "Unknown check.")
        w = self.get_watch(row.watch_id)
        known = datetime.fromisoformat(row.known_at or row.checked_at)
        answer = await self._ask(ws, w, known_at=known)
        return answer.to_dict() if answer is not None else None

    # --- refresh -------------------------------------------------------------------------
    def _remaining_calls(self) -> int | None:
        """Requests the answer model has left today, or None when it cannot be known."""
        try:
            client = self.ctx.client()
            if client is None:
                return None
            cfg = client.config
            pinned = getattr(cfg, "pinned_model", None)
            best = 0
            for name in cfg.roles.get("answer", []):
                if name == pinned:
                    continue  # the eval-pinned model is reserved
                left = max(0, cfg.model(name).rpd - int(client.limiter.used_today(name)))
                best = max(best, left)
            return best
        except Exception as exc:
            log.warning("quota unknown: %s", type(exc).__name__)
            return None

    def _plan(self, ws: Workspace) -> tuple[list[WatchRow], list[WatchRow], str | None]:
        """(active watches, those that need a re-ask, nothing_new_since)."""
        active = self.repo.list_watches(ws.id, active_only=True)
        marker = self.repo.article_marker(ws.id)
        need: list[WatchRow] = []
        stamps: list[str] = []
        for w in active:
            last = self._last(w.id)
            good = self._last(w.id, good_only=True)
            if last is None or last.status not in GOOD_STATUSES:
                need.append(w)
            elif good is not None and good.marker != marker:
                need.append(w)
            elif good is not None:
                stamps.append(good.checked_at)
        since = min(stamps) if stamps and not need else None
        return active, need, since

    def estimate(self, ws: Workspace) -> dict[str, Any]:
        active, need, since = self._plan(ws)
        if not active:
            return {"estimated_calls": 0, "watches": 0, "nothing_new_since": None}
        remaining = self._remaining_calls()
        runnable = len(need) if remaining is None else min(len(need), remaining // CALLS_PER_WATCH)
        return {
            "estimated_calls": runnable * CALLS_PER_WATCH,
            "watches": len(need),
            "active_watches": len(active),
            "not_checked_quota": len(need) - runnable,
            "nothing_new_since": since,
        }

    async def refresh(self, ws: Workspace) -> dict[str, Any]:
        if self._resume is not None:
            try:  # sources waiting on quota go first (best effort, never blocks a refresh)
                self._resume(ws)
            except Exception as exc:
                log.warning("resume failed: %s", type(exc).__name__)
        active, need, since = self._plan(ws)
        remaining = self._remaining_calls()
        allowed = len(need) if remaining is None else remaining // CALLS_PER_WATCH
        checks: list[dict[str, Any]] = []
        checked = changed = not_checked = errors = 0
        for index, w in enumerate(need):
            previous = self._last(w.id, good_only=True)
            if index >= allowed:
                not_checked += 1
                last = self._last(w.id)
                if last is not None and last.status == "not_checked_quota":
                    row = last  # already waiting: no new row per refresh
                else:
                    row = self._store_failure(
                        w,
                        _stamp(self._now()),
                        previous,
                        "not_checked_quota",
                        "Not checked yet: the model quota for today is used up.",
                    )
                checks.append(self.check_dict(row, watch=w))
                continue
            try:
                row = await self._check(ws, w, previous)
            except Exception as exc:  # a stored-state problem in one watch must not stop others
                log.error("watch check crashed: %s", type(exc).__name__)
                row = self._store_failure(w, _stamp(self._now()), previous, "error", CHECK_FAILED)
            if row.status in GOOD_STATUSES:
                checked += 1
                changed += 1 if row.changed else 0
            else:
                errors += 1
            checks.append(self.check_dict(row, watch=w))
        out: dict[str, Any] = {
            "checked": checked,
            "changed": changed,
            "not_checked_quota": not_checked,
            "errors": errors,
            "checks": checks,
            "nothing_new_since": since if not need else None,
        }
        return out
