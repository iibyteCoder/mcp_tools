"""Single named definition for every user-facing default and hard limit."""

from __future__ import annotations

from typing import Final

DEFAULT_TIMEOUT: Final = 30.0
"""Seconds a profile waits for one HTTP exchange or Session lock."""

TIMEOUT_MIN: Final = 0.1
"""Smallest timeout a caller may configure; zero would disable the guard."""

DEFAULT_CONCURRENCY: Final = 8
"""Connection budget a runtime opens for one profile."""

MAX_CONCURRENCY: Final = 64
"""Upper bound the CLI accepts so a single process cannot exhaust sockets."""

DEFAULT_PAGE_SIZE: Final = 100
"""Rows requested from one vendor page unless the caller asks for another."""

MAX_PAGE_SIZE: Final = 1_000
"""Largest vendor page the read contract accepts."""

RAW_MAX_BYTES: Final = 262_144
"""Largest raw document the escape hatch prints instead of truncating."""

__all__ = [
    "DEFAULT_CONCURRENCY",
    "DEFAULT_PAGE_SIZE",
    "DEFAULT_TIMEOUT",
    "MAX_CONCURRENCY",
    "MAX_PAGE_SIZE",
    "RAW_MAX_BYTES",
    "TIMEOUT_MIN",
]
