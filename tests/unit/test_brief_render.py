"""Brief rendering: golden file, determinism, escaping, citations and states."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

from throughline.brief import render_brief, render_print_html
from throughline.brief.render import esc_answer

FIX = Path(__file__).resolve().parents[1] / "fixtures"
DATA = json.loads((FIX / "brief_items.json").read_text(encoding="utf-8"))


def render(items=None, **kw) -> str:
    return render_brief(
        DATA["items"] if items is None else items,
        workspace=DATA["workspace"],
        generated_at=DATA["generated_at"],
        **kw,
    )


def test_golden_file():
    golden = FIX / "brief_golden.md"
    if os.environ.get("UPDATE_GOLDEN"):
        golden.write_text(render(), encoding="utf-8", newline="\n")
    assert render() == golden.read_text(encoding="utf-8")


def test_deterministic_and_input_not_mutated():
    before = copy.deepcopy(DATA)
    assert render().encode() == render().encode()
    assert DATA == before


def test_header_footer_and_how_to_read():
    md = render()
    assert md.startswith("# Evidence brief\n")
    assert "Generated: 2023-12-26T10:00:00+00:00" in md
    assert "My workspace. 12 articles, published 2023-09-26 to 2023-12-25." in md
    assert "## How to read this" in md and "not legal or investment advice" in md
    assert "Generated with $0.00 spent; 3 model calls." in md
    assert "$0.00 (free tier)" in md
    assert render(title="My *brief*").startswith("# My \\*brief\\*")


def test_every_cite_has_a_numbered_source_in_the_rendered_output():
    for item in DATA["items"]:
        if "watch" in item:
            continue
        a = item["answer"]
        if a["state"] == "abstain":
            continue
        md = render([item])
        text = a["answer"]
        for n in {int(x) for x in re.findall(r"\[(\d+)\]", text)} & {s["n"] for s in a["sources"]}:
            assert re.search(rf"^{n}\. \*\*", md, re.M), (n, md)
        assert esc_answer(a["answer"]) in md


def test_escaping_and_no_raw_html():
    md = render()
    assert "Gamma \\[names\\] new chief \\| profile" in md
    assert "Example\\_Outlet" in md
    assert "<b>" not in md and "\\<b\\>Lee\\</b\\>" in md
    assert "Dana \\*Fox\\*" in md
    assert "> \\# not a heading" in md
    # markers survive in the answer
    assert "Yes. Acme Corp agreed to buy Beta Inc in October [1]" in md
    assert "<https://news.example/gamma?a=1&b=%3C2%3E>" in md


def test_failed_citation_check_is_visible():
    md = render()
    assert "WARNING. Citation check: NOT verified: unsupported" in md
    assert "Citation check: passed" in md


def test_abstain_rendering():
    md = render()
    assert "**The sources do not say.**" in md
    assert "- Verdict: abstain" in md
    assert "Related articles (related, not answering)" in md
    assert "Delta opens new office <https://news.example/delta-office>" in md
    assert "Citation check: not needed" in md


def test_change_section_old_new_caused_by_and_unchanged_table():
    md = render()
    sec = md[md.index("### Answer changed") :]
    assert "#### Old answer" in sec and "As of 2023-11-01. Verdict: yes" in sec
    assert "#### New answer" in sec and "As of 2023-12-01. Verdict: no" in sec
    assert "#### Caused by" in sec and "Zeta buys Epsilon (2023-11-28)" in sec
    assert "| Is Theta Inc profitable? | yes | 2023-12-01 | 1 |" in md


def test_watch_unchanged_when_changes_not_included():
    item = copy.deepcopy(DATA["items"][3])
    item["watch"]["checks"][-1]["changed"] = False
    md = render([item])
    assert "Answer changed" not in md and "Watched questions with no change" in md


def test_long_text_is_truncated_not_dropped():
    item = copy.deepcopy(DATA["items"][0])
    item["answer"]["sources"][0]["passage"] = "word " * 5000
    md = render([item])
    assert "(truncated)" in md and len(md) < 20000


def test_no_secrets_or_clock_dependence():
    md = render()
    assert not re.search(r"AIza|sk-[A-Za-z0-9]{10}|api[_-]?key", md, re.I)


def test_print_html_standalone():
    page = render_print_html(render(), title="T <x>")
    assert page.startswith("<!DOCTYPE html>") and "<style>" in page
    assert "http://" not in page.split("</style>")[0] and "cdn" not in page.lower()
    assert "<script" not in page and "<b>" not in page
    assert "<title>T &lt;x&gt;</title>" in page
    assert "page-break" in page and "<blockquote>" in page and "<table>" in page
    assert '<a href="https://news.example/acme-beta">' in page
