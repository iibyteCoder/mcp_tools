"""Narrow connection seams the application layer depends on.

Only the members the application actually calls are declared here, one protocol per
consumer surface. The concrete implementations live in ``zentao_cli.adapters`` and are
constructed by ``composition.py``; adapters satisfy these protocols structurally, so no
adapter imports this module and no dependency-injection container is involved.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import JsonValue

from zentao_cli.domain import (
    AuthenticationState,
    BackendCapabilities,
    BackendState,
    DownloadResult,
    IdentitySummary,
    ProbeResult,
)

ReadResult = TypeVar("ReadResult")


class BackendReadPort(Protocol):
    """Backend members touched inside one ``read`` callback."""

    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult: ...

    async def raw_get(self, path: str, params: Mapping[str, str]) -> JsonValue: ...


class ConnectionReadPort(Protocol):
    """Authenticated reads serialized through the connection's budget."""

    async def read(
        self, operation: Callable[[BackendReadPort], Awaitable[ReadResult]]
    ) -> ReadResult: ...


class ConnectionPort(Protocol):
    """Connection facts the application facade exposes without knowing the backend."""

    @property
    def backend_name(self) -> BackendState: ...

    @property
    def capabilities(self) -> BackendCapabilities: ...

    @property
    def authentication(self) -> AuthenticationState: ...

    async def me(self) -> IdentitySummary: ...

    async def server_info(self) -> ProbeResult: ...


__all__ = ["BackendReadPort", "ConnectionPort", "ConnectionReadPort"]
