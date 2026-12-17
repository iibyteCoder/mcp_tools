"""Resource ports independent of vendor authentication details."""

from collections.abc import Mapping
from typing import Protocol

from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.catalog.models import ProjectSummary
from zentao_cli.platform.operations.models import JournalRecord, OperationResult

from .enums import TaskWriteAction
from .models import Task, TaskEdit, TaskPrecondition


class CatalogQueryPort(Protocol):
    """The only catalog capability task scoping needs: list visible projects."""

    async def projects(self) -> tuple[ProjectSummary, ...]: ...


class TaskPort(Protocol):
    async def actor(self) -> str: ...
    async def snapshot(self, task_id: int) -> TaskPrecondition: ...
    async def list(self, project_id: int, limit: int) -> list[Task]: ...
    async def edit(self, task_id: int, before: TaskPrecondition, edit: TaskEdit) -> None: ...


class TaskWritePort(Protocol):
    """Transport the declared-action engine needs: identity, snapshot, one form post."""

    async def actor(self) -> str: ...
    async def snapshot(self, task_id: int) -> TaskPrecondition: ...
    async def submit_task_form(
        self,
        task_id: int,
        action: TaskWriteAction,
        fields: Mapping[str, str],
        comment: str,
    ) -> None: ...


class TaskLegacyWritePort(Protocol):
    """The v1 pipeline handler, kept so journals frozen before this batch still verify."""

    async def apply(self, plan: JsonObject) -> OperationResult: ...
    async def verify(self, record: JournalRecord) -> OperationResult: ...
    async def resume(self, record: JournalRecord) -> OperationResult: ...
