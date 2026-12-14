import json
from pathlib import Path

import httpx
import pytest

from throughline.ingest.fetch import MAX_BYTES, cache_key, fetch_url, is_private_ip

FIX = Path(__file__).parent.parent / "fixtures" / "html"
PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731
URL = "https://news.example.com/2023/10/story"


def fetch(handler, url=URL, tmp_path=None, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return fetch_url(url, client=client, cache_dir=tmp_path, resolver=PUBLIC, **kw)


def html_resp(name="article_jsonld.html", **kw):
    return httpx.Response(
        200, content=(FIX / name).read_bytes(), headers={"content-type": "text/html"}, **kw
    )


def test_ok_and_cached(tmp_path):
    r = fetch(lambda req: html_resp(), tmp_path=tmp_path)
    assert r.reason is None and r.html and r.status == 200 and not r.from_cache
    key = cache_key(URL)
    assert (tmp_path / f"{key}.html").exists()
    meta = json.loads((tmp_path / f"{key}.json").read_text("utf-8"))
    assert meta["status"] == 200 and meta["url_final"] == URL and "fetched_at" in meta


def test_offline_replay_from_cache(tmp_path):
    fetch(lambda req: html_resp(), tmp_path=tmp_path)

    def boom(req):
        raise AssertionError("network used")

    r = fetch(boom, tmp_path=tmp_path)
    assert r.from_cache and r.html and r.reason is None


def test_refresh_bypasses_cache(tmp_path):
    fetch(lambda req: html_resp(), tmp_path=tmp_path)
    r = fetch(lambda req: httpx.Response(404), tmp_path=tmp_path, refresh=True)
    assert r.reason == "http_error" and r.status == 404


@pytest.mark.parametrize("code", [401, 402, 403, 451])
def test_blocked_codes(code, tmp_path):
    assert (
        fetch(lambda req: httpx.Response(code), tmp_path=tmp_path).reason == "blocked_or_paywalled"
    )


@pytest.mark.parametrize("code", [404, 410, 500, 503])
def test_http_error(code, tmp_path):
    r = fetch(lambda req: httpx.Response(code), tmp_path=tmp_path)
    assert r.reason == "http_error" and r.status == code


def test_paywall_wall_page(tmp_path):
    r = fetch(lambda req: html_resp("paywall.html"), tmp_path=tmp_path)
    assert r.reason == "blocked_or_paywalled" and r.html is None


def test_js_shell_fetches_fine(tmp_path):
    assert fetch(lambda req: html_resp("js_shell.html"), tmp_path=tmp_path).reason is None


def test_not_html(tmp_path):
    h = {"content-type": "application/pdf"}
    r = fetch(lambda req: httpx.Response(200, content=b"%PDF-1.4", headers=h), tmp_path=tmp_path)
    assert r.reason == "not_html"


def test_too_large_stream_cap(tmp_path):
    body = b"<html><body>" + b"a" * (6 * 1024 * 1024) + b"</body></html>"
    h = {"content-type": "text/html"}
    r = fetch(lambda req: httpx.Response(200, content=body, headers=h), tmp_path=tmp_path)
    assert r.reason == "too_large" and r.html is None
    assert MAX_BYTES < r.bytes < len(body) + 1


def test_too_large_declared(tmp_path):
    h = {"content-type": "text/html", "content-length": str(MAX_BYTES + 1)}
    r = fetch(lambda req: httpx.Response(200, content=b"x", headers=h), tmp_path=tmp_path)
    assert r.reason == "too_large"


def test_redirect_to_homepage(tmp_path):
    def handler(req):
        if req.url.path == "/":
            return html_resp()
        return httpx.Response(302, headers={"location": "https://news.example.com/"})

    r = fetch(handler, tmp_path=tmp_path)
    assert r.reason == "redirected_to_homepage" and r.url_final == "https://news.example.com/"


def test_normal_redirect_followed(tmp_path):
    def handler(req):
        if req.url.path == "/moved/story":
            return html_resp()
        return httpx.Response(301, headers={"location": "/moved/story"})

    r = fetch(handler, tmp_path=tmp_path)
    assert r.reason is None and r.url_final.endswith("/moved/story")


def test_redirect_loop_capped(tmp_path):
    r = fetch(
        lambda req: httpx.Response(302, headers={"location": str(req.url) + "x"}), tmp_path=tmp_path
    )
    assert r.reason == "http_error"


def test_timeout(tmp_path):
    def handler(req):
        raise httpx.ReadTimeout("slow", request=req)

    assert fetch(handler, tmp_path=tmp_path).reason == "timed_out"


def test_connection_error(tmp_path):
    def handler(req):
        raise httpx.ConnectError("refused", request=req)

    assert fetch(handler, tmp_path=tmp_path).reason == "unreachable"


def test_unexpected_exception_never_raises(tmp_path):
    def handler(req):
        raise RuntimeError("weird")

    assert fetch(handler, tmp_path=tmp_path).reason == "unreachable"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/a/b",
        "http://localhost/a",
        "http://10.0.0.5/a",
        "http://172.16.3.1/a",
        "http://192.168.1.1/a",
        "http://169.254.169.254/latest",
        "http://[::1]/a",
        "http://[fc00::1]/a",
        "ftp://example.com/a",
        "file:///etc/passwd",
    ],
)
def test_private_and_bad_scheme_rejected(url, tmp_path):
    calls = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(r) or html_resp()))
    r = fetch_url(url, client=client, cache_dir=tmp_path, resolver=lambda h: ["127.0.0.1"])
    assert r.reason == "unreachable" and not calls


def test_private_via_dns_and_redirect_rejected(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: html_resp()))
    r = fetch_url(URL, client=client, cache_dir=tmp_path, resolver=lambda h: ["10.1.1.1"])
    assert r.reason == "unreachable"

    def handler(req):
        return httpx.Response(302, headers={"location": "http://169.254.169.254/x/y"})

    assert fetch(handler, tmp_path=tmp_path).reason == "unreachable"


def test_allow_private_for_tests(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: html_resp()))
    r = fetch_url("http://127.0.0.1/a/b", client=client, cache_dir=tmp_path, allow_private=True)
    assert r.reason is None


def test_is_private_ip():
    assert is_private_ip("::ffff:127.0.0.1")
    assert not is_private_ip("93.184.216.34")
