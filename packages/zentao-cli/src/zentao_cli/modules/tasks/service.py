"""Read-only task queries; transport mapping stays in adapters."""

from zentao_cli.domain import CommandError

from .enums import TaskError
from .limits import DEFAULT_TASK_LIMIT, MAX_TASKS_PER_PROJECT
from .models import (
    Task,
    TaskEdit,
    TaskInspection,
    TaskListResult,
)
from .policy import edit_rejection
from .ports import CatalogQueryPort, TaskPort


class TaskService:
    def __init__(self, port: TaskPort, catalog: CatalogQueryPort | None = None) -> None:
        self.port, self.catalog = port, catalog

    async def project_ids(self) -> list[int]:
        if self.catalog is None:
            raise CommandError(TaskError.SCOPE_REQUIRED, "Specify project ID or task IDs")
        return [row.id for row in await self.catalog.projects()]

    async def list(
        self,
        project_id: int | None = None,
        limit: int = DEFAULT_TASK_LIMIT,
        assigned_to: str | None = "me",
    ) -> TaskListResult:
        actor = await self.port.actor() if assigned_to == "me" else assigned_to
        projects = [project_id] if project_id is not None else await self.project_ids()
        items: list[Task] = []
        truncated = False
        for project in projects:
            tasks = await self.port.list(project, MAX_TASKS_PER_PROJECT)
            truncated |= len(tasks) == MAX_TASKS_PER_PROJECT
            items.extend(task for task in tasks if actor is None or task.assigned_to == actor)
        return TaskListResult(
            items=tuple(items[:limit]),
            limit=limit,
            possibly_truncated=truncated or len(items) > limit,
        )

    async def show(self, task_id: int) -> Task:
        return (await self.port.snapshot(task_id)).task

    async def inspect(self, task_id: int) -> TaskInspection:
        before = await self.port.snapshot(task_id)
        return TaskInspection(
            task=before.task,
            editable_fields=tuple(TaskEdit.model_fields),
            supported_target=edit_rejection(before) is None,
        )
