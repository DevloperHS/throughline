"""Plain HTTP fetch of one article URL (SPEC 6.1 step 1).

No JavaScript, no login, no paywall bypass. Every failure maps to a reason; nothing raises.
Raw HTML is cached to ``.cache/html/<sha256(url)>.html`` plus a JSON sidecar so demos replay
offline.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Throughline/0.1 "
    "(personal news reader; +https://github.com/DevloperHS/throughline)"
)
TIMEOUT_S = 15.0
MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5

_PAYWALL_RE = re.compile(
    r"(subscribe (to|now to) (continue|keep|read)|sign in to (continue|read)|"
    r"log in to (continue|read)|create (a free )?account to (continue|read)|"
    r"subscribers? only|already a subscriber|to continue reading|"
    r"enable javascript and cookies to continue|accept (all )?cookies to (continue|read))",
    re.I,
)
_TAG_RE = re.compile(r"<(script|style|noscript)\b.*?</\1>|<[^>]+>", re.I | re.S)


@dataclass
class FetchResult:
    url_final: str
    status: int
    html: str | None
    reason: str | None
    bytes: int
    seconds: float
    from_cache: bool = False

    @property
    def ok(self) -> bool:
        return self.html is not None and self.reason is None


def cache_key(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def _resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return [i[4][0] for i in infos]


def is_private_ip(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_unspecified
        or ip.is_multicast
    )


def host_is_public(host: str, resolver: Callable[[str], list[str]] = _resolve) -> bool:
    """True when every address of ``host`` is public. A host that does not resolve is False."""
    try:
        ipaddress.ip_address(host)
        addrs = [host]
    except ValueError:
        try:
            addrs = resolver(host)
        except OSError:
            return False
    return bool(addrs) and not any(is_private_ip(a) for a in addrs)


def _decode(data: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type, re.I)
    if not m:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", data[:4096], re.I)
        enc = m.group(1).decode("ascii", "ignore") if m else "utf-8"
    else:
        enc = m.group(1)
    try:
        return data.decode(enc, errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def _segments(path: str) -> list[str]:
    return [s for s in path.split("/") if s]


def _is_homepage_redirect(requested: str, final: str) -> bool:
    if requested.rstrip("/") == final.rstrip("/"):
        return False
    rq, fn = _segments(urlsplit(requested).path), _segments(urlsplit(final).path)
    return len(rq) > len(fn) and len(fn) <= 1 and (len(rq) >= 2 or not fn)


def _looks_paywalled(html: str) -> bool:
    text = re.sub(r"\s+", " ", _TAG_RE.sub(" ", html)).strip()
    return len(text) < 3000 and bool(_PAYWALL_RE.search(text))


def _read_cache(url: str, cache_dir: Path) -> FetchResult | None:
    key = cache_key(url)
    html_path, meta_path = cache_dir / f"{key}.html", cache_dir / f"{key}.json"
    if not html_path.exists():
        return None
    try:
        raw = html_path.read_bytes()
        meta = json.loads(meta_path.read_text("utf-8")) if meta_path.exists() else {}
        return FetchResult(
            url_final=meta.get("url_final", url),
            status=int(meta.get("status", 200)),
            html=raw.decode("utf-8", errors="replace"),
            reason=None,
            bytes=len(raw),
            seconds=0.0,
            from_cache=True,
        )
    except (OSError, ValueError):
        return None


def _write_cache(url: str, cache_dir: Path, res: FetchResult) -> None:
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        key = cache_key(url)
        (cache_dir / f"{key}.html").write_text(res.html or "", encoding="utf-8")
        (cache_dir / f"{key}.json").write_text(
            json.dumps(
                {
                    "url": url,
                    "url_final": res.url_final,
                    "status": res.status,
                    "fetched_at": datetime.now(UTC).isoformat(),
                }
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def fetch_url(
    url: str,
    *,
    client: httpx.Client | None = None,
    cache_dir: str | Path = ".cache/html",
    refresh: bool = False,
    allow_private: bool = False,
    resolver: Callable[[str], list[str]] = _resolve,
) -> FetchResult:
    """Fetch one URL. Never raises; failures carry a ``reason``."""
    start = time.monotonic()
    cache_path = Path(cache_dir)

    def fail(reason: str, status: int = 0, final: str | None = None, size: int = 0):
        return FetchResult(final or url, status, None, reason, size, time.monotonic() - start)

    try:
        if not refresh:
            cached = _read_cache(url, cache_path)
            if cached:
                return cached
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
            return fail("unreachable")
        own = client is None
        http = client or httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT})
        try:
            return _get(http, url, cache_path, allow_private, resolver, start, fail)
        finally:
            if own:
                http.close()
    except httpx.TimeoutException:
        return fail("timed_out")
    except Exception:
        return fail("unreachable")


def _get(http, url, cache_path, allow_private, resolver, start, fail) -> FetchResult:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(current)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return fail("unreachable", final=current)
        if not allow_private and not host_is_public(parts.hostname, resolver):
            return fail("unreachable", final=current)
        try:
            with http.stream(
                "GET",
                current,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
                follow_redirects=False,
                timeout=TIMEOUT_S,
            ) as resp:
                status = resp.status_code
                if status in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                    current = urljoin(current, resp.headers["location"])
                    continue
                if status in (401, 402, 403, 451):
                    return fail("blocked_or_paywalled", status, current)
                if status >= 400 or status < 200 or status >= 300:
                    return fail("http_error", status, current)
                ctype = resp.headers.get("content-type", "")
                if ctype and not re.search(r"html|xhtml", ctype, re.I):
                    return fail("not_html", status, current)
                declared = resp.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > MAX_BYTES:
                    return fail("too_large", status, current, int(declared))
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > MAX_BYTES:
                        return fail("too_large", status, current, len(buf))
                ctype_full = ctype
        except httpx.TimeoutException:
            return fail("timed_out", final=current)
        except httpx.HTTPError:
            return fail("unreachable", final=current)
        if _is_homepage_redirect(url, current):
            return fail("redirected_to_homepage", status, current, len(buf))
        html = _decode(bytes(buf), ctype_full)
        if _looks_paywalled(html):
            return fail("blocked_or_paywalled", status, current, len(buf))
        res = FetchResult(current, status, html, None, len(buf), time.monotonic() - start)
        _write_cache(url, cache_path, res)
        return res
    return fail("http_error", 0, current)
