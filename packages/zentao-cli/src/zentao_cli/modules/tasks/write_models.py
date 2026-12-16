"""Typed patch, frozen write plan, expected post-state and verified result."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Final, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from zentao_cli.domain.access import DomainModel
from zentao_cli.platform.operations.workflow import TargetedPlan

from .enums import TaskOperation, TaskStatus, TaskWriteAction, TaskWriteOutcome
from .models import TaskPrecondition

SCHEMA_VERSION: Final = "zentao-cli.task-write/v1"
SCHEMA_VERSION_FIELD: Final = "schema_version"
DATE_FORMAT: Final = "%Y-%m-%d"
EMPTY_DATE: Final = "0000-00-00"
ZERO_HOURS: Final = Decimal("0")
MIN_PRIORITY: Final = 1
MAX_PRIORITY: Final = 4


class TaskWritePatch(DomainModel):
    """Whitelisted field changes; an unset field keeps whatever the task has."""

    name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    assigned_to: str | None = None
    pri: int | None = Field(default=None, ge=MIN_PRIORITY, le=MAX_PRIORITY)
    estimate: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    remaining: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    real_started: date | None = None
    deadline: date | None = None


class TaskWriteExpected(DomainModel):
    """Post-write values the read-back must prove; None means "not asserted"."""

    status: TaskStatus | None = None
    name: str | None = None
    description: str | None = None
    assigned_to: str | None = None
    pri: int | None = None
    estimate: Decimal | None = None
    remaining: Decimal | None = None
    real_started: date | None = None
    deadline: date | None = None
    consumed: Decimal | None = None
    finished_date: date | None = None


class TaskWritePlan(TargetedPlan[TaskPrecondition]):
    """One frozen write intent plus the exact state a read-back has to observe."""

    schema_version: Literal["zentao-cli.task-write/v1"] = "zentao-cli.task-write/v1"
    operation: TaskOperation
    action: TaskWriteAction
    patch: TaskWritePatch = Field(default_factory=TaskWritePatch)
    comment: str | None = None
    finished_date: date | None = None
    consumed_hours: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    expected: TaskWriteExpected
    # Idempotency is decided at planning time: a satisfied target is never posted.
    already_satisfied: bool = False

    @model_validator(mode="after")
    def validate_action_consistency(self) -> Self:
        if self.operation is not self.action.operation:
            raise ValueError("operation must be derived from the action")
        if self.action is not TaskWriteAction.FINISH:
            if self.finished_date is not None or self.consumed_hours is not None:
                raise ValueError("only finish accepts finished_date/consumed_hours")
            return self
        if self.finished_date is None:
            raise ValueError("finish requires an explicit finished_date")
        return self


class TaskWriteResult(DomainModel):
    """Serialized verification result; JSON keys come from this model only."""

    operation_id: UUID
    task_id: int = Field(gt=0)
    action: TaskWriteAction
    outcome: TaskWriteOutcome
    status: TaskStatus
    action_id: int | None = None
    expected: TaskWriteExpected
