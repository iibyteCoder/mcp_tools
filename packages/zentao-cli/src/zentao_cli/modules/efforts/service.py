"""Own effort changes with date/account and aggregate-effect verification."""

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.tasks.enums import TaskError, TaskStatus
from zentao_cli.modules.tasks.ports import TaskPort
from zentao_cli.platform.operations.messages import TARGET_CHANGED
from zentao_cli.platform.operations.models import JournalRecord
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.platform.operations.workflow import OperationPipeline

from .enums import EffortError, EffortOperation
from .limits import MAX_EFFORTS_PER_TASK
from .models import (
    Effort,
    EffortEffects,
    EffortInput,
    EffortListResult,
    EffortPlan,
    EffortPrecondition,
)
from .ports import EffortPort


class EffortService:
    plan_type = EffortPlan
    whole_state_readback = True

    def __init__(
        self,
        port: TaskPort,
        efforts: EffortPort,
        store: OperationStore,
        operation: Literal[EffortOperation.ADD, EffortOperation.EDIT_OWN] = EffortOperation.ADD,
    ) -> None:
        self.port, self.store, self.efforts, self.operation = port, store, efforts, operation
        self.pipeline = OperationPipeline(store)

    async def actor(self) -> str:
        return await self.port.actor()

    async def precondition(self, plan: EffortPlan) -> None:
        if await self.snapshot(plan.target_id) != plan.before:
            raise CommandError(ErrorCode.PLAN_STALE, TARGET_CHANGED)

    async def prepare(self, plan: EffortPlan, record: JournalRecord) -> None:
        return None

    async def readback(self, plan: EffortPlan, record: JournalRecord) -> JsonObject | None:
        return {} if await self.matches(plan) else None

    async def records(
        self, task_id: int, account: str | None = None, work_date: date | None = None
    ) -> list[Effort]:
        records = await self.efforts.list(task_id)
        if len(records) > MAX_EFFORTS_PER_TASK:
            raise CommandError(
                EffortError.READ_LIMIT_EXCEEDED, "Effort collection exceeds 10000 records"
            )
        if any(record.task_id != task_id for record in records):
            raise CommandError(
                EffortError.TARGET_MISMATCH, "Effort response contains a different task"
            )
        if len({record.id for record in records}) != len(records):
            raise CommandError(EffortError.DUPLICATE_RECORD, "Effort IDs must be unique")
        return [
            record
            for record in records
            if (account is None or record.account == account)
            and (work_date is None or record.work_date == work_date)
        ]

    async def list_efforts(
        self, task_id: int, account: str | None = None, work_date: date | None = None
    ) -> EffortListResult:
        if account == "me":
            account = await self.port.actor()
        return EffortListResult(items=tuple(await self.records(task_id, account, work_date)))

    async def snapshot(self, task_id: int) -> EffortPrecondition:
        task = await self.port.snapshot(task_id)
        records = await self.records(task_id)
        return EffortPrecondition(task=task, efforts=tuple(records))

    async def plan_effort(
        self, task_id: int, value: EffortInput, effort_id: int | None = None
    ) -> JsonObject:
        actor = await self.port.actor()
        before = await self.snapshot(task_id)
        if before.task.multiple or before.task.task.parent_id != 0:
            raise CommandError(
                TaskError.UNSUPPORTED_TASK, "Only single-person root tasks support effort writes"
            )
        if before.task.task.status in {TaskStatus.CLOSED, TaskStatus.CANCEL}:
            raise CommandError(TaskError.UNSUPPORTED_TASK, "Effort changes require an open task")
        if effort_id is not None:
            matches = [row for row in before.efforts if row.id == effort_id]
            if len(matches) != 1 or matches[0].account != actor:
                raise CommandError(
                    EffortError.NOT_OWN_EFFORT,
                    "Only an existing effort of this account can be edited",
                )
        if (self.operation == EffortOperation.EDIT_OWN) != (effort_id is not None):
            raise CommandError(ErrorCode.INVALID_PLAN, "Effort operation and target disagree")
        plan = EffortPlan(
            operation=self.operation,
            operation_id=uuid4(),
            scope=self.store.scope,
            actor=actor,
            target_id=task_id,
            before=before,
            payload=value,
            effort_id=effort_id,
            effects=EffortEffects(),
        )
        return self.pipeline.freeze(plan)

    async def send(self, plan: EffortPlan, record: JournalRecord) -> None:
        if plan.effort_id is None:
            await self.efforts.add(plan.target_id, plan.payload)
        else:
            await self.efforts.edit(plan.effort_id, plan.payload)

    async def matches(self, plan: EffortPlan) -> bool:
        current = await self.snapshot(plan.target_id)
        prior_ids = {row.id for row in plan.before.efforts}
        matches = [
            row
            for row in current.efforts
            if row.account == plan.actor
            and row.work_date == plan.payload.work_date
            and row.hours == plan.payload.hours
            and row.remaining == plan.payload.remaining
            and row.work == plan.payload.work
            and (
                row.id == plan.effort_id if plan.effort_id is not None else row.id not in prior_ids
            )
        ]
        if len(matches) != 1:
            return False
        current_others = {row.id: row for row in current.efforts if row.id != matches[0].id}
        old_others = {row.id: row for row in plan.before.efforts if row.id != plan.effort_id}
        if current_others != old_others:
            return False
        old = plan.before.task.task
        previous = next((row for row in plan.before.efforts if row.id == plan.effort_id), None)
        consumed = old.consumed + plan.payload.hours - (previous.hours if previous else Decimal(0))
        remaining = old.remaining
        if plan.effort_id is None:
            if (
                not plan.before.efforts
                or max(row.work_date for row in plan.before.efforts) <= plan.payload.work_date
            ):
                remaining = plan.payload.remaining
        elif plan.effort_id == max(row.id for row in plan.before.efforts):
            remaining = plan.payload.remaining
        status, assigned = old.status, old.assigned_to
        if remaining == 0:
            status, assigned = TaskStatus.DONE, old.opened_by
        elif plan.effort_id is None and old.status in {TaskStatus.WAIT, TaskStatus.PAUSE}:
            status, assigned = TaskStatus.DOING, plan.actor
        actual = current.task.task
        return (
            actual.consumed == consumed
            and actual.remaining == remaining
            and actual.status == status
            and actual.assigned_to == assigned
            and actual.name == old.name
            and actual.description == old.description
            and actual.project_id == old.project_id
            and actual.story_id == old.story_id
        )

    async def apply(self, plan: JsonObject) -> JournalRecord:
        outcome = await self.pipeline.apply(self, EffortPlan.model_validate(plan), plan)
        return outcome.record

    async def verify(self, record: JournalRecord) -> JournalRecord:
        return (await self.pipeline.verify(self, record)).record

    async def resume(self, record: JournalRecord) -> JournalRecord:
        return (await self.pipeline.resume(self, record)).record
