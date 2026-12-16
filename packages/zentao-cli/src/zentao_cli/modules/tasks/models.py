"""Task facts and restricted edits; hours are exact decimals."""

from decimal import Decimal
from typing import Literal

from pydantic import Field

from zentao_cli.domain.access import DomainModel
from zentao_cli.domain.capabilities import Permission
from zentao_cli.platform.operations.workflow import TargetedPlan

from .enums import TaskOperation, TaskStatus


class Task(DomainModel):
    id: int = Field(gt=0)
    project_id: int
    name: str
    status: TaskStatus
    assigned_to: str = ""
    estimate: Decimal = Field(default=Decimal(0), ge=0)
    consumed: Decimal = Field(default=Decimal(0), ge=0)
    remaining: Decimal = Field(default=Decimal(0), ge=0)
    last_edited: str = ""
    description: str = ""
    parent_id: int = 0
    story_id: int = 0
    opened_by: str = ""


class TaskEdit(DomainModel):
    name: str | None = Field(default=None, min_length=1)
    assigned_to: str | None = None
    remaining: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    description: str | None = None


class TaskListResult(DomainModel):
    items: tuple[Task, ...]
    limit: int
    possibly_truncated: bool


class TaskEditLimits(DomainModel):
    single_person_root_task_only: bool = True
    remaining_is_estimate: bool = True


class TaskInspection(DomainModel):
    task: Task
    operation: Literal[TaskOperation.EDIT] = TaskOperation.EDIT
    permission: Permission = Permission.UNKNOWN
    editable_fields: tuple[str, ...]
    supported_target: bool
    limits: TaskEditLimits = Field(default_factory=TaskEditLimits)


class TaskAction(DomainModel):
    """One vendor task-history row; the remark keeps the vendor's exact markup."""

    id: int = Field(gt=0)
    actor: str = ""
    action: str
    comment: str = ""


class TaskPrecondition(DomainModel):
    task: Task
    form: dict[str, str]
    multiple: bool = False
    # Write-engine bookkeeping: a commented write is only proven by a new history
    # row, so the snapshot carries the bounded action list. Plans frozen before
    # this field existed stay readable because it defaults to empty.
    actions: tuple[TaskAction, ...] = ()


class TaskEffects(DomainModel):
    expected_status: TaskStatus | None = None
    expected_remaining: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    status: str = "Waiting task with positive consumed and remaining becomes doing"
    remaining: str = "Waiting + zero consumed + unchanged remaining uses estimate"


class TaskPlan(TargetedPlan[TaskPrecondition]):
    schema_version: Literal["zentao-cli.task-plan/v1"] = "zentao-cli.task-plan/v1"
    operation: Literal[TaskOperation.EDIT] = TaskOperation.EDIT
    payload: TaskEdit
    effects: TaskEffects
