"""Task queries and typed mutation plans; transport mapping stays in adapters."""

from decimal import Decimal
from uuid import uuid4

from zentao_cli.domain import CommandError
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.catalog.service import CatalogService
from zentao_cli.platform.operations.models import JournalRecord, OperationError
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.platform.operations.workflow import OperationPipeline

from .enums import TaskError, TaskOperation, TaskStatus
from .limits import DEFAULT_TASK_LIMIT, MAX_TASKS_PER_PROJECT
from .models import (
    Task,
    TaskEdit,
    TaskEffects,
    TaskInspection,
    TaskListResult,
    TaskPlan,
    TaskPrecondition,
)
from .policy import edit_rejection
from .ports import TaskPort


class TaskService:
    operation = TaskOperation.EDIT
    plan_type = TaskPlan
    whole_state_readback = True

    def __init__(
        self, port: TaskPort, store: OperationStore, catalog: CatalogService | None = None
    ) -> None:
        self.port, self.store, self.catalog = port, store, catalog
        self.pipeline = OperationPipeline(store)

    async def actor(self) -> str:
        return await self.port.actor()

    async def precondition(self, plan: TaskPlan) -> None:
        if await self.snapshot(plan.target_id) != plan.before:
            raise CommandError(
                OperationError.PRECONDITION_FAILED, "Target changed after planning"
            )

    async def prepare(self, plan: TaskPlan, record: JournalRecord) -> None:
        return None

    async def readback(self, plan: TaskPlan, record: JournalRecord) -> JsonObject | None:
        return {} if await self.matches(plan) else None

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

    async def snapshot(self, task_id: int) -> TaskPrecondition:
        return await self.port.snapshot(task_id)

    async def plan(self, task_id: int, edit: TaskEdit) -> JsonObject:
        if all(
            value is None
            for value in (edit.name, edit.assigned_to, edit.remaining, edit.description)
        ):
            raise CommandError(TaskError.EMPTY_EDIT, "At least one editable field is required")
        before = await self.port.snapshot(task_id)
        rejection = edit_rejection(before)
        if rejection is not None:
            raise CommandError(TaskError.UNSUPPORTED_TASK, rejection)
        effective_status, effective_remaining = self._expected_state(before.task, edit)
        plan = TaskPlan(
            operation_id=uuid4(),
            scope=self.store.scope,
            actor=await self.port.actor(),
            target_id=task_id,
            before=before,
            payload=edit,
            effects=TaskEffects(
                expected_status=effective_status, expected_remaining=effective_remaining
            ),
        )
        return self.pipeline.freeze(plan)

    async def matches(self, plan: TaskPlan) -> bool:
        old = plan.before.task
        edit = plan.payload
        current = (await self.port.snapshot(plan.target_id)).task
        expected_status, expected_remaining = self._expected_state(old, edit)
        if plan.effects.expected_status is not None:
            expected_status = plan.effects.expected_status
        if plan.effects.expected_remaining is not None:
            expected_remaining = plan.effects.expected_remaining
        return (
            current.id == old.id
            and current.project_id == old.project_id
            and current.name == (old.name if edit.name is None else edit.name)
            and current.description
            == (old.description if edit.description is None else edit.description)
            and current.assigned_to
            == (old.assigned_to if edit.assigned_to is None else edit.assigned_to)
            and current.status == expected_status
            and current.remaining == expected_remaining
            and current.estimate == old.estimate
            and current.consumed == old.consumed
            and current.parent_id == old.parent_id
            and current.story_id == old.story_id
            and current.opened_by == old.opened_by
        )

    async def send(self, plan: TaskPlan, record: JournalRecord) -> None:
        await self.port.edit(plan.target_id, plan.before, plan.payload)

    async def apply(self, plan: JsonObject) -> JournalRecord:
        outcome = await self.pipeline.apply(self, TaskPlan.model_validate(plan), plan)
        return outcome.record

    @staticmethod
    def _expected_state(task: Task, edit: TaskEdit) -> tuple[TaskStatus, Decimal]:
        """Derive Legacy behavior, including early v1 plans without expected fields."""
        status = task.status
        remaining = task.remaining if edit.remaining is None else edit.remaining
        if task.status == TaskStatus.WAIT:
            if task.consumed > 0 and remaining > 0:
                status = TaskStatus.DOING
            elif task.consumed == 0 and remaining == task.remaining and task.estimate > 0:
                remaining = task.estimate
        return status, remaining

    async def verify(self, record: JournalRecord) -> JournalRecord:
        return (await self.pipeline.verify(self, record)).record

    async def resume(self, record: JournalRecord) -> JournalRecord:
        return (await self.pipeline.resume(self, record)).record
