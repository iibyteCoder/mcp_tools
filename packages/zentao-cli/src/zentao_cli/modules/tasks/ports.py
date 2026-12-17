"""Resource ports independent of vendor authentication details."""

from collections.abc import Mapping
from typing import Protocol

from zentao_cli.modules.catalog import ProjectSummary

from .enums import TaskWriteAction
from .models import Task, TaskPrecondition


class CatalogQueryPort(Protocol):
    """The only catalog capability task scoping needs: list visible projects."""

    async def projects(self) -> tuple[ProjectSummary, ...]: ...


class TaskPort(Protocol):
    async def actor(self) -> str: ...
    async def snapshot(self, task_id: int) -> TaskPrecondition: ...
    async def list(self, project_id: int, limit: int) -> list[Task]: ...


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
