"""One defensive egress policy for every external representation."""

from __future__ import annotations

import re
from collections.abc import Mapping

from pydantic import BaseModel

REDACTED = "<redacted>"

_ALWAYS_SENSITIVE_TOKENS = {
    "password",
    "passwd",
    "pwd",
    "token",
    "cookie",
    "authorization",
    "zentaosid",
    "secret",
}
_SENSITIVE_KEYS = {"apikey", "api_key", "setcookie", "set_cookie"}
_QUERY_SECRET = re.compile(
    r"([?&](?:password|passwd|pwd|token|access[_-]?token|refresh[_-]?token|"
    r"session(?:[_-]?id)?|zentaosid|secret|api[_-]?key)=)[^&\s]+",
    flags=re.IGNORECASE,
)
_HEADER_SECRET = re.compile(r"(?im)^((?:authorization|cookie|set-cookie)\s*:\s*)[^\r\n]*")
_AUTH_SCHEME_SECRET = re.compile(r"(?i)\b((?:bearer|token)\s+)[^\s,;]+")
_ASSIGNMENT_SECRET = re.compile(
    r"(?i)\b((?:password|passwd|pwd|access[_-]?token|refresh[_-]?token|"
    r"session[_-]?id|zentaosid|api[_-]?key)\s*[=:]\s*)[^\s,;&]+"
)


def _key_parts(key: object) -> tuple[str, ...]:
    value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key))
    normalized = re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").casefold()
    return tuple(part for part in normalized.split("_") if part)


def _sensitive_key(key: object) -> bool:
    parts = _key_parts(key)
    normalized = "_".join(parts)
    if normalized in _SENSITIVE_KEYS:
        return True
    if any(part in _ALWAYS_SENSITIVE_TOKENS for part in parts):
        return True
    if "session" in parts:
        position = parts.index("session")
        return len(parts) == 1 or any(
            part in {"id", "key", "token", "value"} for part in parts[position + 1 :]
        )
    return len(parts) >= 2 and parts[-2:] == ("api", "key")


def sanitize_text(value: str) -> str:
    """Remove credential-shaped values while preserving useful context."""

    value = _QUERY_SECRET.sub(r"\1<redacted>", value)
    value = _HEADER_SECRET.sub(r"\1<redacted>", value)
    value = _AUTH_SCHEME_SECRET.sub(r"\1<redacted>", value)
    return _ASSIGNMENT_SECRET.sub(r"\1<redacted>", value)


def sanitize_external(value: object) -> object:
    """Return a recursively sanitized copy suitable for any external sink.

    The input is deliberately `object`: this is the one egress gate every
    external representation passes through, including vendor payloads that are
    intentionally left unmodeled, so a narrower parameter type would force
    callers to fake a type instead of redacting it.
    """

    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(value, Mapping):
        return {
            key: REDACTED if _sensitive_key(key) else sanitize_external(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize_external(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_external(item) for item in value)
    if isinstance(value, set):
        return [sanitize_external(item) for item in value]
    if isinstance(value, str):
        return sanitize_text(value)
    return value


__all__ = ["REDACTED", "sanitize_external", "sanitize_text"]
