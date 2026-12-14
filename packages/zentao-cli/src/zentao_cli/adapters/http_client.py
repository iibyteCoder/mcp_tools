"""HTTP client construction that survives real-world proxy bypass variables.

``httpx`` classifies every ``no_proxy`` entry to build its mount table. A bare
IPv6 literal is recognised and installed as ``all://[::1]``, but the bracketed
spelling ``[::1]`` fails that check and drops into the domain branch, producing
the pattern ``all://*[::1]`` and ``httpx.InvalidURL: Invalid port: ':1]'``.
Several shells and runtimes emit the bracketed spelling.

``InvalidURL`` is not an ``httpx.HTTPError`` subclass, so that rejection escaped
the adapters' own error handling and aborted every command before a single
request was sent. Every production client is built here, so the bypass list is
normalised once and callers keep one place to reason about proxy behaviour.
"""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from ipaddress import IPv6Address

import httpx

BYPASS_VARIABLES = ("no_proxy", "NO_PROXY")


def _is_bracketed_ipv6(token: str) -> bool:
    """Return whether ``token`` is a bracketed IPv6 literal httpx mishandles."""
    if not token.startswith("[") or not token.endswith("]"):
        return False
    try:
        IPv6Address(token[1:-1])
    except ValueError:
        return False
    return True


def normalize_bypass_list(value: str) -> str:
    """Rewrite bracketed IPv6 entries into the bare form httpx understands."""
    normalized: list[str] = []
    for entry in value.split(","):
        token = entry.strip()
        if not token:
            continue
        if _is_bracketed_ipv6(token):
            token = token[1:-1]
        if token not in normalized:
            normalized.append(token)
    return ",".join(normalized)


def normalize_bypass_environment(
    environ: MutableMapping[str, str] | None = None,
) -> tuple[str, ...]:
    """Normalise bypass variables in place and report which names changed."""
    target = os.environ if environ is None else environ
    changed: list[str] = []
    for name in BYPASS_VARIABLES:
        current = target.get(name)
        if current is None:
            continue
        normalized = normalize_bypass_list(current)
        if normalized != current:
            target[name] = normalized
            changed.append(name)
    return tuple(changed)


def create_client(
    *,
    base_url: str,
    timeout: float,
    verify: bool,
    transport: httpx.AsyncBaseTransport | None = None,
    headers: dict[str, str] | None = None,
    limits: httpx.Limits | None = None,
) -> httpx.AsyncClient:
    """Build the shared async client after making bypass entries parseable."""
    normalize_bypass_environment()
    return httpx.AsyncClient(
        base_url=base_url,
        timeout=timeout,
        verify=verify,
        transport=transport,
        headers=headers,
        limits=limits if limits is not None else httpx.Limits(),
    )


__all__ = [
    "BYPASS_VARIABLES",
    "create_client",
    "normalize_bypass_environment",
    "normalize_bypass_list",
]
