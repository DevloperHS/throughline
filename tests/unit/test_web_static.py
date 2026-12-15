"""Static checks of the single-page UI in web/ (no browser)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "styles.css").read_text(encoding="utf-8")

REQUIRED_IDS = [
    "workspace", "spent-badge", "banner", "question", "ask-btn", "as-of", "q-count",
    "ask-status", "card-area", "history-list", "source-list", "add-urls", "paste-toggle",
    "quota-meter", "tab-watch", "watch-list", "refresh-btn", "example-list",
    "tab-bench", "view-bench", "bench-body", "history-export-btn", "history-print", "paste-url",
]  # fmt: skip


@pytest.mark.parametrize("ident", REQUIRED_IDS)
def test_html_has_required_id(ident):
    assert f'id="{ident}"' in HTML


def test_html_landmarks_and_language():
    assert '<html lang="en">' in HTML
    for tag in ("<header", "<main", "<aside", "<footer"):
        assert tag in HTML
    assert 'role="status"' in HTML and "aria-live" in HTML
    assert 'name="viewport"' in HTML


def test_question_limit_is_500():
    assert 'maxlength="500"' in HTML and "MAX_Q = 500" in JS


def test_no_external_dependencies():
    for text in (HTML, JS, CSS):
        assert not re.search(r"""(src|href)=["']https?://""", text)
        assert not re.search(r"@import|url\(\s*['\"]?https?://", text)
    assert "<script src=" in HTML and 'src="app.js"' in HTML


def test_dark_mode_and_responsive_rules():
    assert "prefers-color-scheme: dark" in CSS
    assert "max-width: 480px" in CSS


def test_js_never_builds_html_from_strings():
    assert "innerHTML" not in JS and "document.write" not in JS


def test_external_links_use_noopener():
    assert "noopener" in JS and "_blank" in JS


def test_js_uses_contract_endpoints():
    for frag in ("/ask", "/history", "/watches", "/refresh", "/api/brief", "/api/health"):
        assert frag in JS


def test_no_emoji_in_ui_files():
    for text in (HTML, JS, CSS):
        assert not re.search("[\U0001f300-\U0001faff\u2600-\u27bf]", text)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_js_parses():
    subprocess.run(["node", "--check", str(WEB / "app.js")], check=True)


def test_brief_button_uses_the_current_api_contract():
    """The Export brief button posts {workspace_id, ask_ids, watch_ids} and asks for Markdown."""
    assert "/api/brief?format=md" in JS
    for key in ("workspace_id", "ask_ids", "watch_ids", "include_changes"):
        assert key in JS
    assert not re.search(r"\{\s*ask_id\s*:", JS)  # the old single-id body no longer exists
    assert 'post("/api/brief"' not in JS
    assert "content-disposition" in JS.lower()  # the file name comes from the server


def test_brief_print_link_and_selection_controls():
    assert "/api/brief/print?" in JS and "Print view" in JS
    assert 'id="history-export"' in HTML and 'type: "checkbox"' in JS
    assert "watchExport" in JS  # watchlist items can be exported too


def test_paste_form_posts_text_items():
    assert "text_items" in JS
    assert not re.search(r"body\.date\b", JS)


def test_paste_form_has_an_outlet_field_that_is_sent():
    assert 'id="paste-outlet"' in HTML and 'for="paste-outlet"' in HTML
    assert "item.outlet = outlet" in JS and '$("paste-outlet")' in JS


def test_watch_ui_has_a_review_state_and_the_bench_table_scrolls_in_its_box():
    assert "Answer form changed, review" in JS and "needs_review" in JS
    assert ".chip.review" in CSS
    assert "max-width: 600px" in CSS and ".table-wrap" in CSS


def test_benchmark_tab_reads_the_read_only_route():
    assert "/api/benchmark" in JS and "honesty_note" in JS
    assert 'role="tab" id="tab-bench"' in HTML


def test_favicon_and_title():
    assert re.search(r'<link rel="icon" href="data:image/svg\+xml', HTML)
    assert re.search(r"<title>Throughline[^<]+</title>", HTML)


def test_api_down_banner_and_retry_exist():
    assert 'id="banner-retry"' in HTML and "Cannot reach the Throughline server" in JS


def test_no_inline_style_attributes_so_the_csp_can_forbid_them():
    assert not re.search(r'\bstyle:\s*"', JS) and "style=" not in HTML
    assert 'setAttribute("style"' not in JS


def test_key_panel_sends_the_key_only_as_a_header_from_local_storage():
    assert "X-Gemini-Key" in JS and "localStorage" in JS and 'id="key-input"' in HTML
    assert 'type="password"' in HTML
    assert "aistudio.google.com/apikey" in JS


def test_unanswered_card_offers_watch_in_user_workspaces():
    """A "sources don't say" card in a writable workspace can be watched (the best use of Watch)."""
    assert "actions(a, true)" in JS
    assert "function actions(a, watchOnly)" in JS
    assert "!state.ws.read_only" in JS  # never offered on the read-only built-in set
    assert "!a.as_of" in JS  # not offered for a too-early as-of question
