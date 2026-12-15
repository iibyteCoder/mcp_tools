"""Narrow Bug capabilities: reads stay separate from journaled writes."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from zentao_cli.domain import BackendCapabilities, DownloadResult, IdentitySummary, Profile
from zentao_cli.modules.bugs.creation_models import BugFormOptions
from zentao_cli.modules.bugs.models import BugDetail, BugQuery, BugSummary
from zentao_cli.modules.catalog.models import PersonReference


class BugReadPort(Protocol):
    profile_config: Profile
    concurrency: int

    @property
    def backend_name(self) -> str: ...

    def iter_bugs(self, query: BugQuery | None = None) -> AsyncIterator[BugSummary]: ...
    async def bugs(self, query: BugQuery | None = None) -> tuple[BugSummary, ...]: ...
    async def bug(self, bug_id: int) -> BugDetail: ...
    async def bug_details(self, bug_ids: Sequence[int]) -> tuple[BugDetail, ...]: ...
    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult: ...


class BugWritePort(Protocol):
    @property
    def backend_name(self) -> str: ...

    @property
    def capabilities(self) -> BackendCapabilities: ...

    async def me(self) -> IdentitySummary: ...
    async def bug(self, bug_id: int) -> BugDetail: ...
    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult: ...
    async def resolve_bug(self, bug_id: int, payload: Mapping[str, str]) -> dict[str, Any]: ...
    async def assign_bug(self, bug_id: int, assigned_to: str) -> dict[str, Any]: ...
    async def comment_bug(
        self, bug_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> dict[str, Any]: ...
    async def edit_comment(
        self, action_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> dict[str, Any]: ...
    async def upload_image(self, name: str, content: bytes, uid: str) -> dict[str, Any]: ...


class BugFormPort(Protocol):
    """Read-only discovery of the Bug creation form; never writes."""

    @property
    def backend_name(self) -> str: ...

    async def form_options(
        self, product_id: int, project_id: int | None
    ) -> BugFormOptions: ...
    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]: ...


__all__ = ["BugFormPort", "BugReadPort", "BugWritePort"]
