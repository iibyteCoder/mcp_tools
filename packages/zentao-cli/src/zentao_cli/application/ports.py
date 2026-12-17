"""Narrow connection and use-case seams the application layer depends on.

Only the members the application actually calls are declared here, one protocol per
consumer surface. The concrete implementations live in ``zentao_cli.adapters`` and are
constructed by ``composition.py``; adapters satisfy these protocols structurally, so no
adapter imports this module and no dependency-injection container is involved.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Protocol, TypeVar

import httpx
from pydantic import JsonValue

from zentao_cli.domain import (
    AuthenticationState,
    BackendCapabilities,
    BackendState,
    DownloadResult,
    IdentitySummary,
    ProbeResult,
    Profile,
)
from zentao_cli.domain.access import CredentialSource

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


class CredentialPort(Protocol):
    """One resolved credential; the runtime factory receives it unchanged."""

    @property
    def secret(self) -> str | None: ...

    @property
    def source(self) -> CredentialSource: ...

    @property
    def available(self) -> bool: ...


class CredentialResolverPort(Protocol):
    """Resolve one profile's credential without knowing the OS credential store."""

    def __call__(self, profile: Profile, *, required: bool = True) -> CredentialPort: ...


class CredentialStorePort(Protocol):
    """Durable credential operations the access use cases depend on."""

    def store(self, profile: Profile, password: str) -> None: ...

    def clear(self, profile: Profile) -> dict[str, bool]: ...


class ProfileRepositoryPort(Protocol):
    """Configuration persistence the profile use cases call."""

    def config_path(self) -> Path: ...

    def load_profile(self, name: str | None = None) -> Profile: ...

    def list_profiles(self) -> list[str]: ...

    def save_profile(self, profile: Profile, *, make_default: bool = False) -> Path: ...

    def resolve_credential(self, profile: Profile, *, required: bool = True) -> CredentialPort: ...


class ProbePort(Protocol):
    """Unauthenticated server probe."""

    async def __call__(
        self, profile: Profile, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> ProbeResult: ...


class ApplicationRuntimePort(Protocol):
    """Connected runtime members diagnostics read while inside the runtime context."""

    @property
    def backend_name(self) -> str: ...

    @property
    def capabilities(self) -> BackendCapabilities: ...

    @property
    def authentication(self) -> AuthenticationState: ...

    async def identity(self) -> IdentitySummary: ...

    async def server_info(self) -> ProbeResult: ...


class SessionVaultPort(Protocol):
    """Opaque session-cache handle forwarded to the runtime factory.

    The application layer never calls vault methods; the adapter that owns the
    runtime does. This marker keeps the factory signature honest without
    leaking the adapter's session model into the application layer.
    """


class RuntimeFactoryPort(Protocol):
    """Construct the runtime context manager from profile and transport seams."""

    def __call__(
        self,
        profile: Profile,
        *,
        concurrency: int = ...,
        transport: httpx.AsyncBaseTransport | None = None,
        credential: CredentialPort | None = None,
        session_vault: SessionVaultPort | None = None,
    ) -> AbstractAsyncContextManager[ApplicationRuntimePort]: ...


__all__ = [
    "ApplicationRuntimePort",
    "BackendReadPort",
    "ConnectionPort",
    "ConnectionReadPort",
    "CredentialPort",
    "CredentialResolverPort",
    "CredentialStorePort",
    "ProbePort",
    "ProfileRepositoryPort",
    "RuntimeFactoryPort",
    "SessionVaultPort",
]
