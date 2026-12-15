"""Task estimate records are the OSS 12.4.2 effort source."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from zentao_cli.domain.access import DomainModel
from zentao_cli.modules.tasks.models import TaskPrecondition
from zentao_cli.platform.operations.workflow import TargetedPlan

from .enums import EffortOperation


class EffortInput(DomainModel):
    work_date: date
    hours: Decimal = Field(gt=0, allow_inf_nan=False)
    remaining: Decimal = Field(ge=0, allow_inf_nan=False)
    work: str = Field(min_length=1)


class Effort(DomainModel):
    work_date: date
    hours: Decimal = Field(ge=0, allow_inf_nan=False)
    remaining: Decimal = Field(ge=0, allow_inf_nan=False)
    work: str = ""
    id: int = Field(gt=0)
    task_id: int = Field(gt=0)
    account: str = Field(min_length=1)


class EffortPrecondition(DomainModel):
    task: TaskPrecondition
    efforts: tuple[Effort, ...]


class EffortListResult(DomainModel):
    items: tuple[Effort, ...]
    source: Literal["task-estimate"] = "task-estimate"
    complete: bool = True


class EffortEffects(DomainModel):
    remaining: str = "Explicit estimate; newest date on add, newest ID on edit"
    status: str = "Zero remaining finishes; add may start wait/paused task"
    assignment: str = "Finish assigns opener; start assigns current account"


class EffortPlan(TargetedPlan[EffortPrecondition]):
    schema_version: Literal["zentao-cli.effort-plan/v1"] = "zentao-cli.effort-plan/v1"
    operation: Literal[EffortOperation.ADD, EffortOperation.EDIT_OWN]
    payload: EffortInput
    effort_id: int | None = Field(default=None, gt=0)
    effects: EffortEffects
