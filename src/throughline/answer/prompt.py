"""The answer prompt: a versioned template whose hash is the first line of every prompt.

Editing ``answer.v1.txt`` changes the cache key (the version and a sha256 prefix are part of the
prompt text), the same scheme as the extraction prompt.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROMPT_DIR = Path(__file__).resolve().parents[1] / "prompts"
_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class EvidenceLine:
    """One evidence item as the model sees it."""

    n: int
    header: str  # "The Verge, 2023-10-08, "Title"": where the item comes from
    text: str


def template_path(version: str) -> Path:
    return PROMPT_DIR / f"{version}.txt"


def load_template(version: str) -> str:
    return template_path(version).read_text(encoding="utf-8").replace("\r\n", "\n")


def prompt_sha256(version: str) -> str:
    return hashlib.sha256(load_template(version).encode("utf-8")).hexdigest()


def prompt_id(version: str) -> str:
    return f"{version} sha256:{prompt_sha256(version)[:16]}"


def render_evidence(lines: Sequence[EvidenceLine]) -> str:
    out = []
    for line in lines:
        text = _WS_RE.sub(" ", line.text).strip()
        out.append(f"[{line.n}] ({line.header})\n{text}")
    return "\n\n".join(out)


def render_problems(previous: str | None, problems: Sequence[dict[str, Any]]) -> str:
    """The retry section: the failed answer and one line per problem, empty on the first call."""
    if not previous and not problems:
        return ""
    lines = ["", "Your previous answer failed the citation check.", f"Previous answer: {previous}"]
    lines.append("Problems:")
    for p in problems:
        kind = p.get("kind")
        if kind == "uncited":
            lines.append(f'- No citation number: "{p.get("sentence", "")}"')
        elif kind == "unknown":
            nums = ", ".join(f"[{n}]" for n in p.get("numbers", []))
            lines.append(f"- {nums} is not in the evidence. Cite only listed numbers.")
        elif kind == "unsupported":
            missing = ", ".join(p.get("missing", []))
            cited = ", ".join(f"[{n}]" for n in p.get("cited", []))
            lines.append(
                f'- "{p.get("sentence", "")}" cites {cited}, but these words are not in the cited '
                f"item: {missing}"
            )
    lines.append(
        "Write the answer again. Quote the cited evidence closely: copy its exact words, put a "
        "citation at the end of every sentence, and cite only listed numbers. If the evidence "
        "cannot support an answer, reply exactly: Insufficient information."
    )
    return "\n".join(lines) + "\n"


def build_prompt(
    version: str,
    question: str,
    evidence: Sequence[EvidenceLine],
    *,
    previous: str | None = None,
    problems: Sequence[dict[str, Any]] = (),
) -> str:
    values = {
        "QUESTION": question.strip(),
        "EVIDENCE": render_evidence(evidence),
        "PROBLEMS": render_problems(previous, problems),
    }
    # One pass, so text inside the question or evidence is never treated as a placeholder.
    body = re.sub(
        r"\{\{(QUESTION|EVIDENCE|PROBLEMS)\}\}",
        lambda m: values[m.group(1)],
        load_template(version),
    )
    return f"{prompt_id(version)}\n\n{body}"
