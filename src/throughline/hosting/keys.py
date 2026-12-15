"""Visitor key handling: format check, hashing, log redaction. No key is ever stored here."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets

KEY_HEADER = "x-gemini-key"
_KEY_RE = re.compile(r"^[A-Za-z0-9_.\-]{20,128}$")
# Google API keys start with AIza; the pattern is only a safety net for log lines.
_REDACT_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")
REDACTED = "[redacted]"


def valid_key(value: str) -> bool:
    return bool(_KEY_RE.fullmatch(value or ""))


def key_hash(key: str) -> str:
    """Stable id of a key for per-key limits. One-way; the key itself is never kept."""
    return hashlib.sha256(b"throughline-key:" + key.encode("utf-8")).hexdigest()[:24]


def new_salt() -> bytes:
    return secrets.token_bytes(16)


def ip_hash(ip: str, salt: bytes) -> str:
    return hashlib.sha256(salt + ip.encode("utf-8")).hexdigest()[:20]


def redact(text: str) -> str:
    return _REDACT_RE.sub(REDACTED, text)


_installed = False


def install_log_redaction() -> None:
    """Redact Google-style keys from every log record's message (idempotent)."""
    global _installed
    if _installed:
        return
    old = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = old(*args, **kwargs)
        try:
            if isinstance(record.msg, str):
                record.msg = redact(record.msg)
            if isinstance(record.args, tuple) and record.args:
                record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        except Exception:  # logging must never break a request
            pass
        return record

    logging.setLogRecordFactory(factory)
    _installed = True
