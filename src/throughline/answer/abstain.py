"""The abstain state and its payload (SPEC 6.5).

Minimal on purpose: ``missing`` terms and the closest retrieved article titles. Issue #12 extends
``build_abstain`` (richer card, "related, not answering" labels) without changing the callers.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

REASON_NOT_ANSWERABLE = "not_answerable"  # check_answerable said the terms are not grounded
REASON_NO_EVIDENCE = "no_evidence"  # retrieval returned nothing usable (or nothing before as_of)
REASON_INSUFFICIENT = "insufficient_information"  # the model said the evidence cannot answer

MESSAGE = "Insufficient information in these sources."


def build_abstain(
    reason: str,
    *,
    missing: Iterable[str] = (),
    related: Sequence[dict[str, Any]] = (),
    note: str | None = None,
) -> dict[str, Any]:
    """Payload of an abstain card: why, what was missing, closest articles (not answering)."""
    return {
        "reason": reason,
        "message": MESSAGE,
        "missing": [m for m in dict.fromkeys(missing) if m],
        "related": [dict(r) for r in related],
        "note": note,
    }
