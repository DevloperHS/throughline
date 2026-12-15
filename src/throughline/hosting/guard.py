"""ASGI guard for the API: security headers, body size limit, write rate limit, visitor key and
session cookie (D-185 to D-188).

The key header and the session token are exposed to the routes through context variables set per
request, so nothing is stored on the app, and the key is never written anywhere.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from throughline.hosting.keys import KEY_HEADER, ip_hash, valid_key

visitor_key_var: ContextVar[str | None] = ContextVar("visitor_key", default=None)
session_token_var: ContextVar[str | None] = ContextVar("session_token", default=None)
visitor_id_var: ContextVar[str] = ContextVar("visitor_id", default="local")

SESSION_COOKIE = "tl_session"
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{22,64}$")
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'self' https://huggingface.co https://*.huggingface.co"
)
SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
]


class IpRateLimiter:
    """Sliding one-minute window per hashed visitor address, in memory."""

    def __init__(self, per_minute: int, *, clock: Callable[[], float] = time.time) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def allow(self, visitor: str) -> tuple[bool, int]:
        """(allowed, seconds to wait when not)."""
        if self.per_minute <= 0:
            return True, 0
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(visitor, deque())
            while q and q[0] <= now - 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False, max(1, int(q[0] + 60 - now) + 1)
            q.append(now)
            if len(self._hits) > 5000:  # forget idle visitors
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - 60]:
                    self._hits.pop(k, None)
            return True, 0


@dataclass
class GuardConfig:
    hosted: bool = False
    max_body_bytes: int = 0
    write_rate_per_min: int = 0
    proxy_hops: int = 1
    salt: bytes = b""
    clock: Callable[[], float] = field(default=time.time, repr=False)


def client_ip(scope: dict[str, Any], hops: int) -> str:
    """The visitor address. Behind a proxy it is the entry ``hops`` from the right of
    X-Forwarded-For (the proxy appends the address it saw; entries to the left can be forged)."""
    headers = {k: v for k, v in scope.get("headers", [])}
    fwd = headers.get(b"x-forwarded-for", b"").decode("latin-1")
    if hops > 0 and fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
        if parts:
            return parts[0]
    client = scope.get("client")
    return client[0] if client else "unknown"


def _json_response(status: int, code: str, message: str, extra: list | None = None):
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        *SECURITY_HEADERS,
        *(extra or []),
    ]
    return status, headers, body


class _TooLarge(BaseException):  # not Exception: FastAPI turns those into a 400 while reading
    pass


class GuardMiddleware:
    def __init__(self, app: Any, config: GuardConfig) -> None:
        self.app = app
        self.cfg = config
        self.limiter = IpRateLimiter(config.write_rate_per_min, clock=config.clock)

    async def _reply(self, send: Any, status: int, headers: list, body: bytes) -> None:
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cfg = self.cfg
        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET")
        headers = {k: v for k, v in scope.get("headers", [])}
        is_api = path.startswith("/api/")
        visitor = ip_hash(client_ip(scope, cfg.proxy_hops), cfg.salt)

        # 1. body size
        limit = cfg.max_body_bytes
        if limit > 0:
            declared = headers.get(b"content-length")
            if declared and declared.isdigit() and int(declared) > limit:
                st, hd, body = _json_response(413, "payload_too_large", _too_large(limit))
                await self._reply(send, st, hd, body)
                return

        # 2. write rate limit
        if method in _WRITE_METHODS and is_api:
            ok, wait = self.limiter.allow(visitor)
            if not ok:
                st, hd, body = _json_response(
                    429,
                    "rate_limited",
                    f"Too many requests. Try again in {wait} seconds.",
                    [(b"retry-after", str(wait).encode())],
                )
                await self._reply(send, st, hd, body)
                return

        # 3. visitor key (kept in a context variable for this request only)
        key: str | None = None
        raw_key = headers.get(KEY_HEADER.encode())
        if raw_key:
            candidate = raw_key.decode("latin-1").strip()
            if not valid_key(candidate):
                st, hd, body = _json_response(
                    400, "invalid_key", "That does not look like a Gemini API key."
                )
                await self._reply(send, st, hd, body)
                return
            key = candidate

        # 4. session cookie (hosted copy, API calls only)
        token: str | None = None
        minted: bytes | None = None
        if cfg.hosted and is_api:
            token = _cookie(headers.get(b"cookie", b"").decode("latin-1"), SESSION_COOKIE)
            if token is None or not _TOKEN_RE.fullmatch(token):
                token = secrets.token_urlsafe(24)
                attrs = f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; Max-Age=86400"
                https = (
                    scope.get("scheme") == "https"
                    or headers.get(b"x-forwarded-proto", b"").split(b",")[0].strip() == b"https"
                )
                # Over https the cookie also works inside the Hugging Face page frame.
                attrs += "; SameSite=None; Secure" if https else "; SameSite=Lax"
                minted = attrs.encode()

        t_key = visitor_key_var.set(key)
        t_tok = session_token_var.set(token)
        t_vis = visitor_id_var.set(visitor)

        received = 0

        async def limited_receive() -> dict[str, Any]:
            nonlocal received
            msg = await receive()
            if msg["type"] == "http.request" and limit > 0:
                received += len(msg.get("body", b""))
                if received > limit:
                    raise _TooLarge
            return msg

        started = False

        async def wrapped_send(msg: dict[str, Any]) -> None:
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
                hdrs = list(msg.get("headers", []))
                present = {k.lower() for k, _ in hdrs}
                for k, v in SECURITY_HEADERS:
                    if k not in present:
                        hdrs.append((k, v))
                if is_api and b"cache-control" not in present:
                    hdrs.append((b"cache-control", b"no-store"))
                if minted:
                    hdrs.append((b"set-cookie", minted))
                msg = {**msg, "headers": hdrs}
            await send(msg)

        try:
            await self.app(scope, limited_receive, wrapped_send)
        except _TooLarge:
            if not started:
                st, hd, body = _json_response(413, "payload_too_large", _too_large(limit))
                await self._reply(send, st, hd, body)
        finally:
            visitor_key_var.reset(t_key)
            session_token_var.reset(t_tok)
            visitor_id_var.reset(t_vis)


def _too_large(limit: int) -> str:
    return f"That request is too large (the limit is {limit // 1024} KB)."


def _cookie(header: str, name: str) -> str | None:
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return None
