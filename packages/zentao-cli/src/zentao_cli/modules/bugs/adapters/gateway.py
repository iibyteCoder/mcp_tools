from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.domain import (
    ApiError,
    BackendCapabilities,
    ConfigurationError,
    DownloadResult,
    IdentitySummary,
)
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.bugs.adapters.creation import (
    build_assignables,
    build_form_options,
    creation_adapter,
)
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.adapters.legacy import LegacyBugAdapter
from zentao_cli.modules.bugs.adapters.rest import RestBugAdapter
from zentao_cli.modules.bugs.creation_models import BugFormOptions
from zentao_cli.modules.bugs.enums import BugVendorField
from zentao_cli.modules.bugs.models import (
    BugDetail,
    BugQuery,
    BugScope,
    BugStatus,
    BugSummary,
    Page,
)
from zentao_cli.modules.catalog.models import PersonReference


def _records(value: Any) -> list[Mapping[str, Any]]:
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _integer(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _bug_summary(raw: Mapping[str, Any]) -> BugSummary:
    bug_id = _integer(raw.get("id"))
    if bug_id is None:
        raise ApiError("Bug 缺少有效 ID")
    return BugSummary(
        id=bug_id,
        title=str(raw.get("title") or ""),
        status=str(raw.get("status") or ""),
        project_id=_integer(raw.get("project")),
        product_id=_integer(raw.get("product")),
        assigned_to=str(raw.get(BugVendorField.ASSIGNED_TO.value) or "") or None,
        severity=_integer(raw.get("severity")),
        priority=_integer(raw.get("pri")),
        opened_by=str(raw.get("openedBy") or "") or None,
    )


class BugGateway:
    def __init__(self, connection: ZentaoGateway) -> None:
        self.connection = connection
        self.profile_config = connection.profile_config
        self.concurrency = connection.concurrency

    @property
    def backend_name(self) -> str:
        return self.connection.backend_name

    @property
    def capabilities(self) -> BackendCapabilities:
        return self.connection.capabilities

    async def me(self) -> IdentitySummary:
        return await self.connection.me()

    async def _bug_page(self, query: BugQuery, target_id: int | None, page: int) -> Page:
        data = await self.connection.read(
            lambda backend: resource_adapter(backend).bug_page(query, target_id, page)
        )
        raw_items = _records(data.get("bugs", data.get("data", [])))
        items = [_bug_summary(raw) for raw in raw_items]
        allowed = {status.value for status in query.statuses if status is not BugStatus.ALL}
        if allowed:
            items = [item for item in items if item.status in allowed]
        if query.assigned_to:
            items = [item for item in items if item.assigned_to == query.assigned_to]
        if query.keywords:
            needle = query.keywords.casefold()
            items = [item for item in items if needle in item.title.casefold()]
        raw_pager = data.get("pager")
        pager: Mapping[str, Any] = raw_pager if isinstance(raw_pager, dict) else {}
        total = _integer(pager.get("recTotal") or data.get("recTotal"))
        has_more = (
            page * query.page_size < total
            if total is not None
            else len(raw_items) >= query.page_size
        )
        return Page(
            items=tuple(items),
            page=page,
            page_size=query.page_size,
            total=total,
            has_more=has_more,
        )

    async def iter_bugs(self, query: BugQuery | None = None) -> AsyncIterator[BugSummary]:
        query = query or BugQuery()
        if query.scope is BugScope.PROJECT:
            targets: tuple[int | None, ...] = tuple(query.project_ids)
        elif query.scope is BugScope.PRODUCT:
            targets = tuple(query.product_ids)
        else:
            targets = (None,)
        emitted = 0
        if len(targets) == 1:
            page_number = 1
            while True:
                page = await self._bug_page(query, targets[0], page_number)
                for item in page.items:
                    yield item
                    emitted += 1
                    if query.limit is not None and emitted >= query.limit:
                        return
                if not page.has_more:
                    return
                page_number += 1

        queue: asyncio.Queue[BugSummary | Exception | None] = asyncio.Queue(
            maxsize=max(2, self.concurrency * 2)
        )

        async def produce(target_id: int | None) -> None:
            page_number = 1
            try:
                while True:
                    page = await self._bug_page(query, target_id, page_number)
                    for item in page.items:
                        await queue.put(item)
                    if not page.has_more:
                        return
                    page_number += 1
            except Exception as error:
                await queue.put(error)
            finally:
                await queue.put(None)

        tasks = [asyncio.create_task(produce(target_id)) for target_id in targets]
        completed = 0
        try:
            while completed < len(tasks):
                queue_item = await queue.get()
                if queue_item is None:
                    completed += 1
                elif isinstance(queue_item, Exception):
                    raise queue_item
                else:
                    yield queue_item
                    emitted += 1
                    if query.limit is not None and emitted >= query.limit:
                        return
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def bugs(self, query: BugQuery | None = None) -> tuple[BugSummary, ...]:
        return tuple([item async for item in self.iter_bugs(query)])

    async def bug(self, bug_id: int) -> BugDetail:
        data = await self.connection.read(lambda backend: resource_adapter(backend).bug(bug_id))
        return build_bug_detail(data)

    async def bug_details(self, bug_ids: Sequence[int]) -> tuple[BugDetail, ...]:
        results: list[BugDetail | None] = [None] * len(bug_ids)

        async def fetch(index: int, bug_id: int) -> None:
            results[index] = await self.bug(bug_id)

        async with asyncio.TaskGroup() as group:
            for index, bug_id in enumerate(bug_ids):
                group.create_task(fetch(index, bug_id))
        return tuple(item for item in results if item is not None)

    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult:
        return await self.connection.read(
            lambda backend: backend.download_file(file_id, extension, destination)
        )

    async def resolve_bug(self, bug_id: int, payload: Mapping[str, str]) -> dict[str, Any]:
        return await self.connection.write(
            lambda backend: resource_adapter(backend).resolve_bug(bug_id, payload)
        )

    async def assign_bug(self, bug_id: int, assigned_to: str) -> dict[str, Any]:
        return await self.connection.write(
            lambda backend: resource_adapter(backend).assign_bug(bug_id, assigned_to)
        )

    async def comment_bug(
        self, bug_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> dict[str, Any]:
        return await self.connection.write(
            lambda backend: resource_adapter(backend).comment_bug(bug_id, body, uid, images)
        )

    async def upload_image(self, name: str, content: bytes, uid: str) -> dict[str, Any]:
        return await self.connection.write(
            lambda backend: resource_adapter(backend).upload_image(name, content, uid)
        )

    async def edit_comment(
        self, action_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> dict[str, Any]:
        return await self.connection.write(
            lambda backend: resource_adapter(backend).edit_comment(action_id, body, uid, images)
        )

    async def form_options(
        self, product_id: int, project_id: int | None
    ) -> BugFormOptions:
        data = await self.connection.read(
            lambda backend: creation_adapter(backend).form_options(
                product_id, project_id or 0
            )
        )
        return build_form_options(data)

    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]:
        content = await self.connection.read(
            lambda backend: creation_adapter(backend).assignables_html(
                product_id, project_id or 0
            )
        )
        return build_assignables(content)

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]:
        return await self.connection.read(
            lambda backend: creation_adapter(backend).create_page_builds(
                product_id, branch, module_id, project_id
            )
        )

    async def create_bug(self, payload: JsonObject) -> JsonObject:
        return await self.connection.write(
            lambda backend: creation_adapter(backend).create_bug(payload)
        )


def resource_adapter(backend: BackendPort) -> LegacyBugAdapter | RestBugAdapter:
    if isinstance(backend, LegacySessionBackend):
        return LegacyBugAdapter(backend)
    if isinstance(backend, RestV1Backend):
        return RestBugAdapter(backend)
    raise ConfigurationError("Unsupported resource backend")
