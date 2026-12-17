"""Capability-specific seams for the external ZenTao system."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import JsonValue

from zentao_cli.domain import BackendCapabilities, BackendState, DownloadResult
from zentao_cli.domain.json import JsonObject


class IdentityPort(Protocol):
    async def authenticate(self, account: str, password: str) -> None: ...
    async def profile(self) -> JsonObject: ...


class FileReadPort(Protocol):
    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult: ...


class RawReadPort(Protocol):
    # Vendor payload: the value is decoded JSON and is deliberately unmodeled.
    async def raw_get(self, path: str, params: Mapping[str, str]) -> JsonValue: ...


class BackendPort(IdentityPort, FileReadPort, RawReadPort, Protocol):
    name: BackendState
    capabilities: BackendCapabilities


class LegacySessionPort(Protocol):
    http: httpx.AsyncClient

    def session_params(self, extra: Mapping[str, str] | None = None) -> dict[str, str]: ...


class RestSessionPort(Protocol):
    # Query parameters, not a payload: scalars only, matching what httpx accepts.
    async def get_object(
        self, path: str, params: Mapping[str, str | int | float | bool] | None = None
    ) -> JsonObject: ...
