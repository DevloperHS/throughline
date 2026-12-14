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
